"""Default-off existing JV update-route branch for one isolated Stage pilot."""
from datetime import UTC, datetime
import hashlib
import hmac
import re
import json
import os

from django.db import IntegrityError, transaction
from rest_framework.response import Response

from database.models import IdempotencyRecord
from .shopware_stage_localized import LocalizedPilot, ShopwareStageLocalizedWriter, parse_original_content
from .shopware_stage_pilot_auth import stage_admin_with_csrf
from .shopware_stage_read import ShopwareStageReader, StageReadCredentials, StageReadError
from .source_config import jv_site_catalog


_SCOPE = "shopware.stage.jv.localized.once"


def _credentials(prefix: str) -> StageReadCredentials:
    return StageReadCredentials(os.getenv(prefix + "_CLIENT_ID", ""), os.getenv(prefix + "_CLIENT_SECRET", ""))


def _unique_fields(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Ambiguous pilot configuration")
    return data


def apply_shopware_localized_pilot(request, ean: str) -> Response:
    if os.getenv("APP_ENV") != "stage" or os.getenv("JV_SHOPWARE_STAGE_PROVIDER", "") != "shopware-localized-pilot":
        return Response({"code": "shopware_localized_pilot_disabled"}, status=503)
    if not stage_admin_with_csrf(request):
        return Response({"code": "shopware_pilot_admin_session_required"}, status=403)
    body = request.data
    try:
        if set(body) != {"shopware_localized"}:
            raise ValueError
        content = parse_original_content(body["shopware_localized"])
    except (TypeError, ValueError):
        return Response({"code": "shopware_localized_fields_only"}, status=422)
    try:
        config = os.getenv("JV_SHOPWARE_STAGE_LOCALIZED_PILOT", "")
        if not config or len(config) > 8192:
            raise ValueError
        pilot = LocalizedPilot(**json.loads(config, object_pairs_hook=_unique_fields))
        existing_sites = {row["site_key"] for row in jv_site_catalog(lambda key: key)}
        if pilot.site_key not in existing_sites:
            raise ValueError
        read = _credentials("JV_SHOPWARE_STAGE_READ")
        write = _credentials("JV_SHOPWARE_STAGE_WRITE")
        if not all((read.client_id, read.client_secret, write.client_id, write.client_secret)) or read.client_id == write.client_id:
            raise ValueError
    except (TypeError, ValueError):
        return Response({"code": "shopware_exact_pilot_configuration_required"}, status=503)
    if request.query_params.get("site_key") != pilot.site_key or ean != pilot.article:
        return Response({"code": "shopware_pilot_target_not_approved"}, status=403)

    expected = os.getenv("JV_SHOPWARE_STAGE_LOCALIZED_SHA256", "")
    bound = {"site_key": pilot.site_key, "article": pilot.article, "ean": pilot.ean, "product_id": pilot.product_id,
             "channel_id": pilot.sales_channel_id, "language_id": pilot.language_id, "currency_id": pilot.currency_id,
             "locale_code": pilot.locale_code, "currency_code": pilot.currency_code, "fields": content.fields()}
    encoded = json.dumps(bound, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if not re.fullmatch(r"[0-9a-f]{64}", expected) or not hmac.compare_digest(hashlib.sha256(encoded).hexdigest(), expected):
        return Response({"code": "shopware_localized_payload_not_owner_approved"}, status=403)

    reservation = None

    def reserve_once(payload: bytes) -> None:
        nonlocal reservation
        # Globally scopes this pilot to the same product/language regardless of any
        # caller idempotency header, draft changes or a repeated click.
        if not transaction.get_autocommit():
            raise StageReadError("shopware_durable_reservation_required")
        try:
            with transaction.atomic(durable=True):
                reservation = IdempotencyRecord.objects.create(
                    scope=_SCOPE, idem_key=f"{pilot.product_id}:{pilot.language_id}",
                    request_hash=hashlib.sha256(payload).hexdigest(), state="processing",
                    expires_at=datetime(9999, 1, 1, tzinfo=UTC),
                )
        except IntegrityError:
            raise StageReadError("shopware_localized_pilot_already_claimed") from None

    writer = ShopwareStageLocalizedWriter(pilot, write, enabled=True)
    try:
        writer.apply_once(
            reader=ShopwareStageReader(read, enabled=True), content=content, reserve_once=reserve_once,
        )
    except StageReadError as exc:
        if reservation is not None:
            reservation.error_code = "shopware_localized_outcome_unknown"
            reservation.state = "unknown"
            reservation.save(update_fields=["error_code", "state", "updated_at"])
            return Response({"code": "shopware_localized_outcome_unknown"}, status=409)
        code = str(exc)
        return Response({"code": code}, status=409 if code.endswith("already_claimed") else 422)

    reservation.state = "completed"
    reservation.save(update_fields=["state", "updated_at"])
    return Response({"provider": "shopware-stage", "site_key": pilot.site_key, "localized_readback": "confirmed"})
