"""Explicit existing JV entry point for a single owner-pinned Stage CREATE."""
from decimal import Decimal, InvalidOperation
import hashlib
import hmac
import json
import os
import re

from rest_framework.response import Response

from .shopware_payload import ApprovedPrice
from .shopware_field_coverage import review_unmapped_transmitted_fields
from .shopware_stage_inactive_create import ApprovedLegacyMeasure, ScalarCreateMappings, ShopwareStageInactiveScalarCreator, reconcile_inactive_scalar
from .shopware_stage_localized import LocalizedPilot, parse_original_content
from .shopware_stage_localized_view import _credentials, _unique_fields
from .shopware_stage_pilot_auth import stage_admin_with_csrf
from .shopware_stage_read import ShopwareStageReader, StageReadError
from .shopware_stage_targets import read_stage_site_targets
from .source_config import jv_site_catalog


_DIGEST = re.compile(r"[0-9a-f]{64}")
_DECIMAL = re.compile(r"[0-9]{1,12}(?:\.[0-9]{1,4})?")


def approved_payload_hash(value: dict) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                                     allow_nan=False).encode("utf-8")).hexdigest()


def _decimal(value: object) -> Decimal:
    if not isinstance(value, str) or not _DECIMAL.fullmatch(value):
        raise ValueError("Exact decimal string required")
    return Decimal(value)


def load_create_pilot():
    raw = os.getenv("JV_SHOPWARE_STAGE_PINNED_CREATE", "")
    if not raw or len(raw) > 30000:
        raise ValueError("No owner-pinned CREATE policy")
    config = json.loads(raw, object_pairs_hook=_unique_fields)
    if not isinstance(config, dict) or set(config) != {"pilot", "mappings", "measure", "request_sha256", "completion"}:
        raise ValueError("Incomplete owner-pinned CREATE policy")
    if not isinstance(config["request_sha256"], str) or not _DIGEST.fullmatch(config["request_sha256"]):
        raise ValueError("Missing exact owner-approved payload fingerprint")
    pilot = LocalizedPilot(**config["pilot"])
    if pilot.site_key not in {row["site_key"] for row in jv_site_catalog(lambda key: key)}:
        raise ValueError("SITE JV key is not configured")
    fields = dict(config["mappings"])
    fields["expected_tax_rate"] = _decimal(fields.get("expected_tax_rate"))
    refs = ScalarCreateMappings(**fields)
    units = dict(config["measure"])
    units["purchase_unit"] = _decimal(units.get("purchase_unit"))
    units["reference_unit"] = _decimal(units.get("reference_unit"))
    measure = ApprovedLegacyMeasure(**units)
    measure.fields()
    read = _credentials("JV_SHOPWARE_STAGE_READ")
    write = _credentials("JV_SHOPWARE_STAGE_WRITE")
    if not all((read.client_id, read.client_secret, write.client_id, write.client_secret)) or read.client_id == write.client_id:
        raise ValueError("Separate Stage integration identities required")
    return pilot, refs, config["request_sha256"], config["completion"], read, write, measure, {
        "pilot": config["pilot"], "mappings": config["mappings"], "measure": config["measure"],
    }


def apply_pinned_shopware_create(request) -> Response:
    if os.getenv("APP_ENV") != "stage" or os.getenv("JV_SHOPWARE_STAGE_PROVIDER") != "shopware-pinned-create":
        return Response({"code": "shopware_pinned_create_disabled"}, status=503)
    if not stage_admin_with_csrf(request):
        return Response({"code": "shopware_pinned_create_admin_origin_csrf_required"}, status=403)
    try:
        pilot, refs, fingerprint, completion, read, write, measure, approved_bindings = load_create_pilot()
        from .shopware_stage_completion_recipe import parse_completion_recipe
        recipe = parse_completion_recipe(completion, pilot=pilot)
        enabled_sites = {item["site_key"] for item in jv_site_catalog(lambda key: key)}
        if any(entry.key not in enabled_sites for entry in recipe.storefronts):
            raise ValueError("A storefront must be explicitly enabled before use")
        recipe_digest = approved_payload_hash({**approved_bindings, "completion": completion})
    except (TypeError, ValueError, InvalidOperation, StageReadError):
        return Response({"code": "shopware_pinned_create_configuration_required"}, status=503)
    if request.query_params.get("site_key") != pilot.site_key:
        return Response({"code": "shopware_pinned_create_site_not_approved"}, status=403)
    payload = request.data
    if not isinstance(payload, dict):
        return Response({"code": "shopware_pinned_create_fields_unresolved"}, status=422)
    if set(payload) == {"shopware_complete_step"}:
        from database.models import IdempotencyRecord
        from .shopware_stage_completion import complete_shopware_stage_step
        from .shopware_stage_completion_recipe import parse_completion_recipe
        record = IdempotencyRecord.objects.filter(scope="shopware.stage.jv.inactive.scalar.once",
                                                   idem_key=f"product:{pilot.product_id}", state="completed").first()
        try:
            if record is None or not record.response_payload.get("storefront_keys"):
                raise ValueError
            recipe = parse_completion_recipe(completion, pilot=pilot, selected_keys=record.response_payload["storefront_keys"])
        except ValueError:
            return Response({"code": "shopware_storefront_selection_not_verified"}, status=409)
        return complete_shopware_stage_step(requested=payload["shopware_complete_step"], recipe=recipe,
                                           pilot=pilot, read=read, write=write, approved_fingerprint=fingerprint,
                                           approved_recipe_digest=recipe_digest)
    if set(payload) not in ({"shopware_inactive_create"}, {"shopware_reconcile_scalar"}):
        return Response({"code": "shopware_pinned_create_fields_unresolved"}, status=422)
    reconcile = "shopware_reconcile_scalar" in payload
    source = payload["shopware_reconcile_scalar" if reconcile else "shopware_inactive_create"]
    try:
        required = {"article", "ean", "manufacturer_number", "name", "description", "stock", "gross", "net", "linked", "storefronts", "legacy_uvp", "legacy_source_evidence"}
        seo = {"metaTitle", "metaDescription", "keywords"}
        if not isinstance(source, dict) or not required <= set(source) <= required | seo:
            raise ValueError
        from .shopware_stage_completion_recipe import parse_completion_recipe
        recipe = parse_completion_recipe(completion, pilot=pilot, selected_keys=source["storefronts"])
        source = source | {"storefronts": list(recipe.selected_keys)}
        if source["article"] != pilot.article or source["ean"] != pilot.ean or not hmac.compare_digest(
            approved_payload_hash({**approved_bindings, "scalar": source, "completion": completion}), fingerprint,
        ):
            return Response({"code": "shopware_create_body_not_owner_approved"}, status=403)
        blockers = review_unmapped_transmitted_fields(
            source["legacy_source_evidence"], original_ean=pilot.ean,
            approved_legacy_units=(measure.legacy_unit_id, measure.legacy_reference_unit_id, measure.legacy_package_count),
        )
        if blockers:
            return Response({"code": "shopware_legacy_transmitted_fields_unmapped", "fields": list(blockers)}, status=422)
        content = parse_original_content({key: source[key] for key in ({"name", "description"} | seo) if key in source})
        price = ApprovedPrice(_decimal(source["gross"]), _decimal(source["net"]), source["linked"])
        uvp = source["legacy_uvp"]
        if not isinstance(uvp, dict) or set(uvp) != {"gross", "net", "linked"}:
            raise ValueError("Explicit original UVP evidence required")
        reference = ApprovedPrice(_decimal(uvp["gross"]), _decimal(uvp["net"]), uvp["linked"])
        inputs = dict(pilot=pilot, mappings=refs, read_credential=read,
                      manufacturer_number=source["manufacturer_number"], price=price, stock=source["stock"],
                      content=content, approved_policy_digest=fingerprint, approved_recipe_digest=recipe_digest,
                      storefront_keys=recipe.selected_keys, measure=measure, legacy_uvp=reference)
        if not reconcile:
            selected = set(recipe.selected_keys)
            selected_bindings = {entry.key: entry for entry in recipe.storefronts if entry.key in selected}
            verified = read_stage_site_targets(ShopwareStageReader(read, enabled=True),
                                               {key: entry.domain for key, entry in selected_bindings.items()})
            for item in verified:
                approved = selected_bindings[item.binding.site_key]
                if (item.binding.target.sales_channel_id, item.binding.target.currency_id, item.currency_code) != (
                    approved.channel_id, approved.currency_id, approved.currency,
                ):
                    raise StageReadError("shopware_selected_storefront_binding_unverified")
            # A channel currency may differ from the base price currency. No FX or extra price rows here.
        result = (reconcile_inactive_scalar(**inputs) if reconcile else
                  ShopwareStageInactiveScalarCreator(app_env="stage", enabled=True).create_once(
                      write_credential=write, **inputs,
                  ))
    except (TypeError, ValueError, InvalidOperation):
        return Response({"code": "shopware_pinned_create_fields_unresolved"}, status=422)
    except StageReadError as exc:
        return Response({"code": str(exc)}, status=409)
    return Response({"provider": "shopware-stage", "state": result.state, "product_id": result.product_id,
                     "deferred": list(result.deferred), "activation_allowed": False})
