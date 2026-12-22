"""Read-only admin workbench view. No source calls and no credential output."""
import json
import os

from django.middleware.csrf import get_token
from rest_framework.response import Response

from database.models import IdempotencyRecord
from .shopware_field_coverage import MAPPED, UNMAPPED
from .shopware_stage_completion_recipe import parse_completion_recipe
from .shopware_stage_create_view import approved_payload_hash, load_create_pilot
from .shopware_stage_localized import LocalizedPilot
from .shopware_stage_localized_view import _unique_fields


def _admin_read(request):
    session = getattr(request, "session", {})
    return (session.get("auth_source") == "backend_token_bridge" and session.get("role") == "admin"
            and bool(str(session.get("user") or "").strip()))


def preview_shopware_workbench(request):
    def reply(value, status=200):
        return Response(value, status=status, headers={"Cache-Control": "no-store"})

    if os.getenv("APP_ENV") != "stage" or not _admin_read(request):
        return reply({"code": "shopware_stage_workbench_unavailable"}, 403)
    mode = os.getenv("JV_SHOPWARE_STAGE_PROVIDER", "")
    toggles = os.getenv("JV_SHOPWARE_STAGE_TOGGLE_ENABLED") == "1"
    if mode not in ("shopware-pinned-create", "shopware-localized-pilot") and not toggles:
        return reply({"code": "shopware_stage_workbench_disabled"}, 503)
    site = request.query_params.get("site_key")
    result = {"site": site, "mapped": MAPPED, "unmapped": UNMAPPED, "activation_automatically_allowed": False}
    try:
        if mode == "shopware-pinned-create":
            pilot, refs, fingerprint, raw_recipe, _, _, measure, bindings = load_create_pilot()
            recipe_digest = approved_payload_hash({**bindings, "completion": raw_recipe})
            if site == pilot.site_key:
                scalar = IdempotencyRecord.objects.filter(
                    scope="shopware.stage.jv.inactive.scalar.once", idem_key=f"product:{pilot.product_id}",
                ).first()
                selected = scalar.response_payload.get("storefront_keys") if scalar else None
                recipe = parse_completion_recipe(raw_recipe, pilot=pilot, selected_keys=selected)
                phase_rows = IdempotencyRecord.objects.filter(
                    scope="shopware.stage.jv.inactive.completion.once",
                    idem_key__in=[f"{pilot.product_id}:{phase}" for phase in recipe.steps],
                )
                recorded = {row.idem_key.split(":", 1)[1]: row.state for row in phase_rows}
                scalar_state = "not_started" if scalar is None else scalar.state
                binding_matches = scalar is None or (scalar.response_payload.get("owner_policy_digest") == fingerprint
                                                     and scalar.response_payload.get("owner_recipe_digest") == recipe_digest)
                next_step = next((step for step in recipe.steps if recorded.get(step) != "completed"), None)
                if (not binding_matches or scalar_state != "completed" or
                        (next_step is not None and next_step in recorded)):
                    next_step = None
                result["create"] = {
                    "article": pilot.article, "ean": pilot.ean, "product_uuid": pilot.product_id,
                    "locale": pilot.locale_code, "currency": pilot.currency_code,
                    "phase": scalar_state if binding_matches else "scope_changed",
                    "association_states": {step: recorded.get(step, "pending") for step in recipe.steps},
                    "next_step": next_step, "categories": list(recipe.categories),
                    "storefronts": [{"key": entry.key, "domain": entry.domain, "currency": entry.currency,
                                     "channel_id": entry.channel_id} for entry in recipe.storefronts],
                    "selected_storefronts": list(recipe.selected_keys),
                    "ordered_media": [{"id": link, "media_id": media} for link, media in recipe.ordered_media],
                    "cover_id": recipe.cover_id, "tax_id": refs.tax_id, "tax_rate": str(refs.expected_tax_rate),
                    "manufacturer_id": refs.manufacturer_id, "delivery_id": refs.delivery_time_id,
                    "delivery_min": refs.delivery_min, "delivery_max": refs.delivery_max, "delivery_unit": refs.delivery_unit,
                    "unit_code": measure.unit_code, "purchase_unit": str(measure.purchase_unit),
                    "reference_unit": str(measure.reference_unit), "initial_stock": 1,
                }
        if mode == "shopware-localized-pilot":
            raw = os.getenv("JV_SHOPWARE_STAGE_LOCALIZED_PILOT", "")
            pilot = LocalizedPilot(**json.loads(raw, object_pairs_hook=_unique_fields))
            if site == pilot.site_key:
                result["localized"] = {"article": pilot.article}
        if toggles:
            raw = os.getenv("JV_SHOPWARE_STAGE_PINNED_TOGGLE", "")
            configured = json.loads(raw, object_pairs_hook=_unique_fields)
            toggle = LocalizedPilot(**configured["pilot"])
            if site == toggle.site_key and configured["kind"] in ("single", "sofort"):
                state = IdempotencyRecord.objects.filter(
                    scope="shopware.stage.jv.toggle.once", idem_key=toggle.product_id,
                ).values_list("state", flat=True).first()
                result["toggle"] = {"kind": configured["kind"], "ean": toggle.ean, "article": toggle.article,
                                    "mode": configured["mode"], "phase": state or "not_started"}
    except (TypeError, ValueError, KeyError):
        return reply({"code": "shopware_stage_workbench_configuration_invalid"}, 503)
    if not any(key in result for key in ("create", "localized", "toggle")):
        return reply({"code": "shopware_stage_workbench_site_not_configured"}, 404)
    result["csrf_token"] = get_token(request._request)
    return reply(result)
