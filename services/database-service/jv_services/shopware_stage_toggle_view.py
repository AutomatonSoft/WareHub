"""Default-off existing endpoint branch, never a bulk or generic fallback."""
from datetime import UTC, datetime
import hashlib
import http.client
import json
import os
import re
import ssl

from django.db import IntegrityError, transaction
from rest_framework.response import Response

from database.models import IdempotencyRecord, Kid
from .shopware_identity import _valid_id
from .shopware_stage_completion_transport import read_links, verify_channel_aliases, scoped_request
from .shopware_stage_create_view import approved_payload_hash
from .shopware_stage_localized import LocalizedPilot, _write_access_token
from .shopware_stage_localized_view import _credentials, _unique_fields
from .shopware_stage_pilot_auth import stage_admin_with_csrf
from .shopware_stage_read import Resource, ShopwareStageReader, StageReadError, _STAGE_HOST, _TIMEOUT_SECONDS
from .shopware_stage_targets import read_stage_site_targets
from .shopware_stage_toggle import plan_toggle, toggle_readback_matches
from .source_config import jv_site_catalog


def _apply_toggle_once(plan, *, pilot, bearer, authorized_visibility_id):
    product_path = f"/api/product/{pilot.product_id}"
    visibility_path = f"/api/product-visibility/{authorized_visibility_id}"
    allowed = (
        plan.method == "PATCH" and plan.path == product_path and set(plan.payload or {}) == {"active"}
        and type(plan.payload["active"]) is bool
        or plan.method == "POST" and plan.path == "/api/product-visibility"
        and (plan.payload or {}).get("productId") == pilot.product_id
        and plan.payload.get("id") == authorized_visibility_id and plan.payload.get("salesChannelId") == pilot.sales_channel_id
        or plan.method == "DELETE" and plan.path == visibility_path and plan.payload is None
    )
    if not allowed or not _valid_id(authorized_visibility_id):
        raise StageReadError("shopware_toggle_operation_not_allowed")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    conn = http.client.HTTPSConnection(_STAGE_HOST, port=443, timeout=_TIMEOUT_SECONDS, context=context)
    try:
        conn.request(plan.method, plan.path, None if plan.payload is None else json.dumps(plan.payload).encode(), {
            "Authorization": "Bearer " + bearer, "Content-Type": "application/json", "Accept": "application/json",
            "sw-language-id": pilot.language_id, "sw-skip-trigger-flow": "1",
        })
        with conn.getresponse() as response:
            if response.status not in (200, 204):
                raise StageReadError("shopware_toggle_result_unknown")
    except (OSError, http.client.HTTPException):
        raise StageReadError("shopware_toggle_result_unknown") from None
    finally:
        conn.close()


def _product(reader, bearer, pilot):
    row = reader._detail_with_bearer(bearer, Resource.PRODUCT, pilot.product_id)
    if (row.get("productNumber") != pilot.article or row.get("ean") != pilot.ean or "parentId" not in row
            or row["parentId"] is not None or type(row.get("childCount")) is not int or row["childCount"] != 0
            or type(row.get("active")) is not bool):
        raise StageReadError("shopware_toggle_exact_product_not_verified")
    return row


def _links(bearer, pilot):
    return tuple((row["id"], row.get("salesChannelId"), row.get("visibility"))
                 for row in read_links(Resource.VISIBILITY, pilot=pilot, bearer=bearer))


def apply_shopware_stage_toggle(request, *, kind: str):
    if os.getenv("APP_ENV") != "stage" or os.getenv("JV_SHOPWARE_STAGE_TOGGLE_ENABLED") != "1":
        return Response({"code": "shopware_stage_toggle_disabled"}, status=503)
    if not stage_admin_with_csrf(request):
        return Response({"code": "shopware_toggle_admin_origin_csrf_required"}, status=403)
    outer = request.data
    if not isinstance(outer, dict) or set(outer) != {"shopware_stage_toggle"}:
        return Response({"code": "shopware_single_toggle_fields_only"}, status=422)
    body = outer["shopware_stage_toggle"]
    try:
        if not isinstance(body, dict) or set(body) != ({"site_key", "ean", "active", "kid_id"}
                                                       if kind == "sofort" else {"site_key", "ean", "active"}):
            raise ValueError
        raw = os.getenv("JV_SHOPWARE_STAGE_PINNED_TOGGLE", "")
        if not raw or len(raw) > 16384:
            raise ValueError
        config = json.loads(raw, object_pairs_hook=_unique_fields)
        names = {"pilot", "kind", "mode", "visibility_id", "visibility", "channel_domains", "request_sha256"}
        if not isinstance(config, dict) or set(config) != names or config["kind"] != kind:
            raise ValueError
        pilot = LocalizedPilot(**config["pilot"])
        if (pilot.site_key not in {row["site_key"] for row in jv_site_catalog(lambda key: key)}
                or body["site_key"] != pilot.site_key or body["ean"] != pilot.ean or type(body["active"]) is not bool):
            raise ValueError
        aliases = config["channel_domains"]
        if (not isinstance(aliases, list) or not 0 < len(aliases) <= 20 or pilot.domain not in aliases
                or not all(isinstance(url, str) and 0 < len(url) <= 255 for url in aliases) or len(set(aliases)) != len(aliases)):
            raise ValueError
        fingerprint = config["request_sha256"]
        expected = approved_payload_hash({"request": body, "binding": {key: config[key] for key in names - {"request_sha256"}}})
        if not isinstance(fingerprint, str) or not re.fullmatch(r"[0-9a-f]{64}", fingerprint) or fingerprint != expected:
            raise ValueError
        read, write = _credentials("JV_SHOPWARE_STAGE_READ"), _credentials("JV_SHOPWARE_STAGE_WRITE")
        if not all((read.client_id, read.client_secret, write.client_id, write.client_secret)) or read.client_id == write.client_id:
            raise ValueError
        if kind == "sofort":
            if type(body["kid_id"]) is not int or body["kid_id"] <= 0:
                raise ValueError
            kid = Kid.objects.filter(pk=body["kid_id"], account="JV").values("ean__jv").first()
            if kid is None or kid["ean__jv"] != pilot.ean:
                raise ValueError
    except (TypeError, ValueError):
        return Response({"code": "shopware_exact_toggle_owner_binding_required"}, status=422)
    if not transaction.get_autocommit():
        return Response({"code": "shopware_toggle_durable_claim_unavailable"}, status=503)

    row = None
    try:
        reader = ShopwareStageReader(read, enabled=True)
        target, = read_stage_site_targets(reader, {pilot.site_key: pilot.domain})
        if (target.binding.target.sales_channel_id, target.binding.target.language_id, target.binding.target.currency_id,
                target.locale_code, target.currency_code) != (
            pilot.sales_channel_id, pilot.language_id, pilot.currency_id, pilot.locale_code, pilot.currency_code,
        ):
            raise StageReadError("shopware_toggle_target_unverified")
        bearer = _write_access_token(write)
        verify_channel_aliases(reader, pilot, bearer, aliases)
        product = _product(reader, bearer, pilot)
        links = _links(bearer, pilot)
        # A newly created staged candidate may not be switched before completing its recipe.
        if body["active"] and IdempotencyRecord.objects.filter(
            scope="shopware.stage.jv.inactive.scalar.once", idem_key=f"product:{pilot.product_id}",
        ).exclude(state="completed", response_payload__phase="inactive_recipe_verified").exists():
            raise StageReadError("shopware_toggle_create_recipe_incomplete")
        plan = plan_toggle(product_id=pilot.product_id, channel_id=pilot.sales_channel_id,
                           visibility_id=config["visibility_id"], visibility=config["visibility"],
                           current_active=product["active"], current_links=links, desired_active=body["active"],
                           mode=config["mode"], scoped_aliases_approved=True)
        if plan.method == "POST":
            scoped_request(f"/api/product-visibility/{config['visibility_id']}", method="GET",
                           pilot=pilot, bearer=bearer, language=pilot.language_id)
        with transaction.atomic(durable=True):
            row = IdempotencyRecord.objects.create(
                scope="shopware.stage.jv.toggle.once", idem_key=pilot.product_id,
                request_hash=hashlib.sha256(expected.encode()).hexdigest(),
                state="processing", expires_at=datetime(9999, 1, 1, tzinfo=UTC),
            )
        _apply_toggle_once(plan, pilot=pilot, bearer=bearer, authorized_visibility_id=config["visibility_id"])
        if not toggle_readback_matches(plan, active=_product(reader, bearer, pilot)["active"], links=_links(bearer, pilot)):
            raise StageReadError("shopware_toggle_readback_unverified")
    except IntegrityError:
        return Response({"code": "shopware_toggle_already_claimed"}, status=409)
    except (StageReadError, TypeError, ValueError):
        if row is not None:
            IdempotencyRecord.objects.filter(pk=row.pk, state="processing").update(
                state="unknown", error_code="shopware_toggle_outcome_unknown",
            )
        return Response({"code": "shopware_toggle_outcome_unknown" if row is not None else "shopware_toggle_blocked"}, status=409)
    IdempotencyRecord.objects.filter(pk=row.pk, state="processing").update(state="completed")
    return Response({"provider": "shopware-stage", "site_key": pilot.site_key, "confirmed": True,
                     "mode": config["mode"], "buyer_visibility": "not_proven"})
