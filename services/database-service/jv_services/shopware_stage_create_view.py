"""Explicit existing JV entry point for a single owner-pinned Stage CREATE."""
from decimal import Decimal, InvalidOperation
import hashlib
import hmac
import json
import os
import re

from rest_framework.response import Response

from .shopware_payload import ApprovedPrice
from .shopware_stage_inactive_create import ScalarCreateMappings, ShopwareStageInactiveScalarCreator, reconcile_inactive_scalar
from .shopware_stage_localized import LocalizedPilot, parse_plain_content
from .shopware_stage_localized_view import _credentials, _unique_fields
from .shopware_stage_pilot_auth import stage_admin_with_csrf
from .shopware_stage_read import StageReadError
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
    if not isinstance(config, dict) or set(config) != {"pilot", "mappings", "request_sha256", "completion"}:
        raise ValueError("Incomplete owner-pinned CREATE policy")
    if not isinstance(config["request_sha256"], str) or not _DIGEST.fullmatch(config["request_sha256"]):
        raise ValueError("Missing exact owner-approved payload fingerprint")
    pilot = LocalizedPilot(**config["pilot"])
    if pilot.site_key not in {row["site_key"] for row in jv_site_catalog(lambda key: key)}:
        raise ValueError("SITE JV key is not configured")
    fields = dict(config["mappings"])
    fields["expected_tax_rate"] = _decimal(fields.get("expected_tax_rate"))
    refs = ScalarCreateMappings(**fields)
    read = _credentials("JV_SHOPWARE_STAGE_READ")
    write = _credentials("JV_SHOPWARE_STAGE_WRITE")
    if not all((read.client_id, read.client_secret, write.client_id, write.client_secret)) or read.client_id == write.client_id:
        raise ValueError("Separate Stage integration identities required")
    return pilot, refs, config["request_sha256"], config["completion"], read, write, {
        "pilot": config["pilot"], "mappings": config["mappings"],
    }


def apply_pinned_shopware_create(request) -> Response:
    if os.getenv("APP_ENV") != "stage" or os.getenv("JV_SHOPWARE_STAGE_PROVIDER") != "shopware-pinned-create":
        return Response({"code": "shopware_pinned_create_disabled"}, status=503)
    if not stage_admin_with_csrf(request):
        return Response({"code": "shopware_pinned_create_admin_origin_csrf_required"}, status=403)
    try:
        pilot, refs, fingerprint, completion, read, write, approved_bindings = load_create_pilot()
        from .shopware_stage_completion_recipe import parse_completion_recipe
        recipe = parse_completion_recipe(completion, pilot=pilot)
        recipe_digest = approved_payload_hash({**approved_bindings, "completion": completion})
    except (TypeError, ValueError, InvalidOperation, StageReadError):
        return Response({"code": "shopware_pinned_create_configuration_required"}, status=503)
    if request.query_params.get("site_key") != pilot.site_key:
        return Response({"code": "shopware_pinned_create_site_not_approved"}, status=403)
    payload = request.data
    if not isinstance(payload, dict):
        return Response({"code": "shopware_pinned_create_fields_unresolved"}, status=422)
    if set(payload) == {"shopware_complete_step"}:
        from .shopware_stage_completion import complete_shopware_stage_step
        return complete_shopware_stage_step(requested=payload["shopware_complete_step"], recipe=recipe,
                                           pilot=pilot, read=read, write=write, approved_fingerprint=fingerprint,
                                           approved_recipe_digest=recipe_digest)
    if set(payload) not in ({"shopware_inactive_create"}, {"shopware_reconcile_scalar"}):
        return Response({"code": "shopware_pinned_create_fields_unresolved"}, status=422)
    reconcile = "shopware_reconcile_scalar" in payload
    source = payload["shopware_reconcile_scalar" if reconcile else "shopware_inactive_create"]
    try:
        if not isinstance(source, dict) or set(source) != {"article", "ean", "manufacturer_number", "name", "description", "stock", "gross", "net", "linked"}:
            raise ValueError
        if source["article"] != pilot.article or source["ean"] != pilot.ean or not hmac.compare_digest(
            approved_payload_hash({**approved_bindings, "scalar": source, "completion": completion}), fingerprint,
        ):
            return Response({"code": "shopware_create_body_not_owner_approved"}, status=403)
        content = parse_plain_content({"name": source["name"], "description": source["description"]})
        price = ApprovedPrice(_decimal(source["gross"]), _decimal(source["net"]), source["linked"])
        inputs = dict(pilot=pilot, mappings=refs, read_credential=read,
                      manufacturer_number=source["manufacturer_number"], price=price, stock=source["stock"],
                      content=content, approved_policy_digest=fingerprint, approved_recipe_digest=recipe_digest)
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
