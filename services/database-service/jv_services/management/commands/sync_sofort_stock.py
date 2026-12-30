"""One bounded Shopware Stage stock sync for the configured pilot KID."""
import os
import logging
import time
from datetime import UTC, datetime

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from database.inventory_audit_service import changed_fields
from database.kid_number_utils import primary_kid_number
from database.models import IdempotencyRecord, InventoryChangeLog, Kid, ProductAttributes
from jv_services import sofort_stage_transport as transport
from jv_services.sofort_stage_view import SCOPE, _submit_enabled


class Command(BaseCommand):
    help = "Pull Stage Sofort stock changes; --push also sends an unambiguous local change."

    def add_arguments(self, parser):
        parser.add_argument("--push", action="store_true")
        parser.add_argument("--watch", action="store_true", help="Poll every two minutes; stop on any error.")

    def handle(self, *args, **opts):
        pk = os.getenv("JV_SHOPWARE_STAGE_INTAKE_KID_ID", "")
        if os.getenv("APP_ENV") != "stage" or not pk.isdecimal() or not _submit_enabled(int(pk)):
            raise CommandError("Enabled Shopware Stage pilot KID required")
        pk = int(pk)
        key = f"WH-KID-{pk}"
        try:
            while True:
                self.sync_one(key, pk, opts["push"])
                if not opts["watch"]:
                    return
                time.sleep(120)
        except CommandError as exc:
            logging.getLogger(__name__).warning("SHOPWARE_SOFORT_STOCK_HELD kid=%d reason=%s", pk, exc)
            raise

    def sync_one(self, key, pk, push):
        # One small, per-pilot transaction. Serialize overlapping invocations and commit
        # cursor + observed revision + WareHub quantity together, or none of them.
        with transaction.atomic():
            record, _ = IdempotencyRecord.objects.select_for_update().get_or_create(
                scope=SCOPE + ".stock-sync", idem_key=key,
                defaults={"expires_at": datetime(9999, 1, 1, tzinfo=UTC), "state": "completed"})
            baseline = record.response_payload
            if not baseline:
                baseline = IdempotencyRecord.objects.filter(scope=SCOPE, idem_key=key, state="completed"
                    ).values_list("response_payload", flat=True).first()
            if not baseline or baseline.get("externalId") != key:
                raise CommandError("Missing confirmed intake receipt; no stock changed")
            status, page = transport.stock_page(cursor=baseline.get("cursor"))
            if status != 200:
                raise CommandError(f"Shopware stock feed HTTP {status}; cursor unchanged")
            remote = next((i for i in page["items"] if i["externalId"] == key), None)
            kid = Kid.objects.select_for_update().get(pk=pk, account="JV")
            attrs = ProductAttributes.objects.select_for_update().get(kid=kid)
            if kid.archived or kid.b_ware or kid.in_transit or kid.stock_status not in ("out", "in_stock"):
                raise CommandError("Pilot KID not eligible")
            local = 0 if kid.stock_status == "out" else attrs.quantity
            if type(local) is not int or local < 0:
                raise CommandError("Invalid local stock")
            # A feed row may be old or absent; never push based only on an old page.
            if (push and local != baseline["stock"]) or (remote is None and not page["hasMore"]):
                status, remote = transport.lookup(pk)
                if status != 200:
                    raise CommandError(f"Shopware item read HTTP {status}; stock not confirmed")
            result = "unchanged"
            if remote:
                if (remote["externalId"] != key or remote["productId"] != baseline["productId"]
                    or remote["productNumber"] != baseline["productNumber"]):
                    raise CommandError("Sofort identity changed")
                old, new = baseline["stock"], remote["stock"]
                rev = remote["stockRevision"]
                if rev == baseline["stockRevision"] and old != new:
                    raise CommandError("Inconsistent stock revision")
                if rev < baseline["stockRevision"] and push and local != old:
                    raise CommandError("Stale Shopware item read; no push")
                if rev >= baseline["stockRevision"]:
                    if local != new and old != local and (new != old or rev != baseline["stockRevision"]):
                        raise CommandError("Both stocks changed; operator reconciliation required")
                    if local != new and old == local:
                        if kid.stock_status == "out" and new:
                            raise CommandError("Remote restock conflicts with local OUT; review required")
                        previous = attrs.quantity
                        attrs.quantity = new
                        attrs.save(update_fields=("quantity", "updated_at"))
                        InventoryChangeLog.objects.create(kid=kid, action="product_updated", actor_login="shopware-stage",
                            actor_name="Shopware Stage", place=kid.place or "",kid_number=primary_kid_number(kid.kid_number),
                            changes=changed_fields({"attributes.quantity":previous},{"attributes.quantity":new}),
                            metadata={"source":"shopware_sofort_stock","externalId":key,"stockRevision":rev})
                        result = "pulled"
                    elif local != new and push:
                        status, receipt = transport.submit({"externalId":key,"stock":local,"stockRevision":rev})
                        if (status != 200 or receipt["productId"] != remote["productId"]
                            or receipt["productNumber"] != remote["productNumber"] or receipt["stock"] != local
                            or receipt["stockRevision"] <= rev):
                            raise CommandError(f"Stock update not confirmed (HTTP {status}); reconcile before retry")
                        remote = receipt
                        result = "pushed"
                    baseline = remote
            record.response_payload = {**baseline, "cursor":page["nextCursor"]}
            record.save(update_fields=("response_payload","updated_at"))
        self.stdout.write(f"{key}: {result}; more={page['hasMore']}")
