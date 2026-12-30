"""An explicitly incomplete inactive Stage CREATE (scalar fields only)."""
from dataclasses import dataclass
from decimal import Decimal
import hashlib
import http.client
import json
import re
import ssl
from urllib.parse import urlencode

from .shopware_identity import SiteTarget, _valid_id
from .shopware_payload import ApprovedPrice, LocalizedContent
from .shopware_stage_localized import LocalizedPilot, _write_access_token, parse_original_content
from .shopware_stage_read import Resource, ShopwareStageReader, StageReadCredentials, StageReadError, _STAGE_HOST, _TIMEOUT_SECONDS, _exchange, _search_request
from .shopware_stage_targets import read_stage_site_targets


_DEFERRED = ("categories", "main_categories", "media_and_cover", "channel_visibility")
_FIELDS = ("id", "productNumber", "ean", "active", "taxId", "manufacturerId", "manufacturerNumber",
           "deliveryTimeId", "stock", "price", "name", "description")
_SEO_FIELDS = ("metaTitle", "metaDescription", "keywords")
_UNIT_FIELDS = ("unitId", "purchaseUnit", "referenceUnit")


@dataclass(frozen=True)
class ScalarCreateMappings:
    tax_id: str
    manufacturer_id: str
    delivery_time_id: str
    product_wide_references_approved: bool
    expected_tax_rate: Decimal = Decimal("-1")
    delivery_min: int = -1
    delivery_max: int = -1
    delivery_unit: str = ""

    def __post_init__(self):
        if (self.product_wide_references_approved is not True
                or not all(_valid_id(v) for v in (self.tax_id, self.manufacturer_id, self.delivery_time_id))
                or not isinstance(self.expected_tax_rate, Decimal) or not self.expected_tax_rate.is_finite()
                or not 0 <= self.expected_tax_rate <= 100
                or type(self.delivery_min) is not int or type(self.delivery_max) is not int
                or not 0 <= self.delivery_min <= self.delivery_max or self.delivery_unit not in ("hour", "day", "week", "month", "year")):
            raise ValueError("Exact product-wide tax, manufacturer and delivery bindings required")


@dataclass(frozen=True)
class ApprovedLegacyMeasure:
    unit_id: str
    unit_code: str
    legacy_unit_id: int
    legacy_reference_unit_id: int
    legacy_package_count: int
    purchase_unit: Decimal
    reference_unit: Decimal

    def fields(self) -> dict:
        if (not _valid_id(self.unit_id) or not isinstance(self.unit_code, str) or not self.unit_code.strip()
                or any(type(item) is not int or item < 1 for item in (
                    self.legacy_unit_id, self.legacy_reference_unit_id, self.legacy_package_count,
                ))
                or not all(isinstance(value, Decimal) and value.is_finite() and 0 < value <= 10**9
                           for value in (self.purchase_unit, self.reference_unit))
                or self.purchase_unit != self.legacy_package_count):
            raise ValueError("Exact approved legacy unit and reference quantity mapping required")
        return {"unitId": self.unit_id, "purchaseUnit": self.purchase_unit, "referenceUnit": self.reference_unit}


def _check_linked_tax(price: ApprovedPrice, rate: Decimal) -> None:
    if price.linked and abs(price.gross - price.net * (1 + rate / Decimal(100))) > Decimal("0.01"):
        raise ValueError("Linked original price does not match the approved tax rate")


@dataclass(frozen=True)
class InactiveScalarCreateResult:
    product_id: str
    state: str = "inactive_scalar_confirmed"
    deferred: tuple[str, ...] = _DEFERRED


def _validate_ean(ean: str) -> bool:
    return (isinstance(ean, str) and re.fullmatch(r"(?:[0-9]{8}|[0-9]{12,14})", ean) is not None
            and sum(int(digit) * (1 if i % 2 == 0 else 3) for i, digit in enumerate(reversed(ean))) % 10 == 0)


def _equivalent_eans(ean: str) -> tuple[str, ...]:
    if not _validate_ean(ean):
        raise ValueError("Invalid source EAN")
    canonical = ean.zfill(14)
    return tuple(canonical[-width:] for width in (8, 12, 13, 14) if canonical[:-width].strip("0") == "")


def _exact_json(value: object) -> str:
    """Emit bounded Decimal values as JSON numbers without using binary float."""
    if isinstance(value, Decimal):
        if not value.is_finite() or not 0 < value <= Decimal("999999999999") or not -4 <= value.as_tuple().exponent <= 12:
            raise ValueError("Unsupported price magnitude or precision")
        return format(value, "f")
    if isinstance(value, dict):
        return "{" + ",".join(json.dumps(k) + ":" + _exact_json(v) for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ",".join(_exact_json(v) for v in value) + "]"
    if type(value) in (str, bool, int):
        return json.dumps(value, ensure_ascii=False, allow_nan=False)
    raise ValueError("Unsupported scalar CREATE value")


def build_inactive_scalar_body(
    *, pilot: LocalizedPilot, target: SiteTarget, mappings: ScalarCreateMappings,
    manufacturer_number: str, price: ApprovedPrice, stock: int, content: LocalizedContent,
    measure: ApprovedLegacyMeasure, legacy_uvp: ApprovedPrice,
) -> dict:
    if (
        target.instance_key != "shopware-stage-jv" or
        (target.sales_channel_id, target.language_id, target.currency_id) !=
        (pilot.sales_channel_id, pilot.language_id, pilot.currency_id)
        or not _validate_ean(pilot.ean) or type(stock) is not int or stock != 1
        or manufacturer_number != "JVM" + pilot.ean
    ):
        raise ValueError("Exact approved product, source target and explicit scalar inputs required")
    text = parse_original_content(content.fields())
    base = price.fields(target.currency_id)
    reference = legacy_uvp.fields(target.currency_id)
    _check_linked_tax(price, mappings.expected_tax_rate)
    _check_linked_tax(legacy_uvp, mappings.expected_tax_rate)
    if reference["gross"] <= base["gross"] or reference["net"] <= base["net"]:
        raise ValueError("Legacy UVP is not a verified higher reference price in the base currency")
    return {
        "id": pilot.product_id, "productNumber": pilot.article, "ean": pilot.ean, "active": False,
        "taxId": mappings.tax_id, "manufacturerId": mappings.manufacturer_id,
        "manufacturerNumber": manufacturer_number, "deliveryTimeId": mappings.delivery_time_id,
        "stock": stock, "price": [{**base, "listPrice": reference}], **measure.fields(), **text.fields(),
    }


def _search_total(bearer: str, resource: Resource, *, field: str, value: str) -> int:
    if (resource, field) not in (
        (Resource.PRODUCT, "productNumber"), (Resource.PRODUCT, "ean"), (Resource.VISIBILITY, "productId"),
    ):
        raise StageReadError("shopware_scalar_search_not_allowed")
    path, body = _search_request(resource, 1, value if field == "productNumber" else
                                 "unused" if resource is Resource.PRODUCT else None)
    body["filter"] = [{"type": "equals", "field": field, "value": value}]
    result = _exchange("POST", path, body, bearer)
    total, rows = result.get("total"), result.get("data")
    if type(total) is not int or total < 0 or not isinstance(rows, list) or len(rows) != min(total, 25):
        raise StageReadError("shopware_scalar_catalog_evidence_unverified")
    return total


def _exact_product_http(pilot: LocalizedPilot, bearer: str, *, payload: bytes | None = None) -> dict | None:
    """Only POST /product or GET this explicitly configured ID, never retry."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    conn = http.client.HTTPSConnection(_STAGE_HOST, port=443, timeout=_TIMEOUT_SECONDS, context=context)
    try:
        headers = {"Accept": "application/json", "Authorization": "Bearer " + bearer,
                   "sw-language-id": pilot.language_id}
        if payload is not None:
            headers.update({"Content-Type": "application/json", "sw-skip-trigger-flow": "1"})
            conn.request("POST", "/api/product", body=payload, headers=headers)
        else:
            projection = urlencode([("includes[product][]", name) for name in (*_FIELDS, *_SEO_FIELDS, *_UNIT_FIELDS)])
            conn.request("GET", f"/api/product/{pilot.product_id}?{projection}", headers=headers)
        with conn.getresponse() as response:
            if payload is not None and response.status in (200, 204):
                return {}
            if payload is None and response.status == 404:
                return None
            if (payload is not None or response.status != 200
                    or response.getheader("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json"):
                raise StageReadError("shopware_scalar_transport_unverified")
            raw = response.read(262145)
        if len(raw) > 262144:
            raise StageReadError("shopware_scalar_readback_unverified")
        result = json.loads(raw, parse_float=Decimal)
        data = result.get("data") if isinstance(result, dict) else None
        if not isinstance(data, dict):
            raise StageReadError("shopware_scalar_readback_unverified")
        return data
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        raise StageReadError("shopware_scalar_transport_unverified") from None
    finally:
        conn.close()


def verified_scalar_readback(expected: dict, actual: object, *, visibility_total: int) -> bool:
    if (
        not isinstance(actual, dict) or actual.get("active") is not False
        or type(actual.get("stock")) is not int or not (set(_FIELDS) | set(_UNIT_FIELDS)) <= set(expected) <= (set(_FIELDS) | set(_UNIT_FIELDS) | set(_SEO_FIELDS))
        or type(visibility_total) is not int or visibility_total != 0
    ):
        return False
    rows = actual.get("price")
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        return False
    actual_price = {key: rows[0].get(key) for key in ("currencyId", "gross", "net", "linked")}
    if any(type(actual_price[key]) not in (int, Decimal) for key in ("gross", "net")) or type(actual_price["linked"]) is not bool:
        return False
    ref = rows[0].get("listPrice")
    if not isinstance(ref, dict) or any(type(ref.get(key)) not in (int, Decimal) for key in ("gross", "net")) or type(ref.get("linked")) is not bool:
        return False
    actual_price["listPrice"] = {key: ref.get(key) for key in ("gross", "net", "linked")}
    actual_price["listPrice"]["currencyId"] = ref.get("currencyId", actual_price["currencyId"])
    return (actual_price == expected["price"][0]
            and all(type(actual.get(key)) in (int, Decimal) for key in ("purchaseUnit", "referenceUnit"))
            and all(actual.get(key) == expected[key] for key in expected if key != "price"))


def _reserve(pilot: LocalizedPilot, payload: bytes, *, approved_policy_digest: str, approved_recipe_digest: str, storefront_keys: tuple[str, ...], validate_local=None, claim_evidence=None):
    from datetime import UTC, datetime
    from django.db import IntegrityError, transaction
    from database.ean_ownership import EanOwnershipConflict, protect_catalog_eans
    from database.models import IdempotencyRecord

    if not transaction.get_autocommit():
        raise StageReadError("shopware_durable_reservation_required")
    evidence = hashlib.sha256(payload).hexdigest()
    keys = (f"product:{pilot.product_id}", f"article:{pilot.article.casefold()}", f"ean:{pilot.ean.zfill(14)}")
    try:
        with transaction.atomic(durable=True):
            # NEW_SITE checks and locks Kid/Ean/inventory/pool before taking
            # the canonical slot, in the same order as the TEMU allocator.
            if validate_local is not None:
                validate_local()
            with protect_catalog_eans(pilot.ean):
                return tuple(IdempotencyRecord.objects.create(
                    scope="shopware.stage.jv.inactive.scalar.once", idem_key=key, request_hash=evidence,
                    state="processing", expires_at=datetime(9999, 1, 1, tzinfo=UTC),
                    response_payload={"owner_policy_digest": approved_policy_digest, "owner_recipe_digest": approved_recipe_digest,
                                      "storefront_keys": list(storefront_keys),
                                      **(claim_evidence or {})},
                ) for key in sorted(keys))
    except EanOwnershipConflict:
        raise StageReadError("shopware_inactive_scalar_ean_reserved_for_temu") from None
    except IntegrityError:
        raise StageReadError("shopware_inactive_scalar_create_already_claimed") from None


class ShopwareStageInactiveScalarCreator:
    def __init__(self, *, app_env: str, enabled: bool = False):
        if app_env != "stage" or enabled is not True:
            raise StageReadError("shopware_inactive_scalar_create_disabled")

    def create_once(
        self, *, pilot: LocalizedPilot, mappings: ScalarCreateMappings, read_credential: StageReadCredentials,
        write_credential: StageReadCredentials, manufacturer_number: str, price: ApprovedPrice,
        stock: int, content: LocalizedContent, approved_policy_digest: str, approved_recipe_digest: str,
        storefront_keys: tuple[str, ...], measure: ApprovedLegacyMeasure, legacy_uvp: ApprovedPrice,
    ) -> InactiveScalarCreateResult:
        if not all(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value)
                   for value in (approved_policy_digest, approved_recipe_digest)):
            raise StageReadError("shopware_owner_policy_fingerprint_required")
        if not storefront_keys or len(storefront_keys) != len(set(storefront_keys)):
            raise StageReadError("shopware_exact_storefront_selection_required")
        if read_credential.client_id == write_credential.client_id:
            raise StageReadError("shopware_separate_write_identity_required")
        reader = ShopwareStageReader(read_credential, enabled=True)
        chosen, = read_stage_site_targets(reader, {pilot.site_key: pilot.domain})
        if (chosen.locale_code, chosen.currency_code) != (pilot.locale_code, pilot.currency_code):
            raise StageReadError("shopware_scalar_locale_currency_mismatch")
        expected = build_inactive_scalar_body(
            pilot=pilot, target=chosen.binding.target, mappings=mappings, manufacturer_number=manufacturer_number,
            price=price, stock=stock, content=content, measure=measure, legacy_uvp=legacy_uvp,
        )
        payload = _exact_json(expected).encode("utf-8")
        bearer = _write_access_token(write_credential)
        for resource, item in ((Resource.TAX, mappings.tax_id), (Resource.MANUFACTURER, mappings.manufacturer_id),
                               (Resource.DELIVERY_TIME, mappings.delivery_time_id), (Resource.UNIT, measure.unit_id)):
            reference = reader._detail_with_bearer(bearer, resource, item)
            if resource is Resource.MANUFACTURER and reference.get("name") != "JVMOEBEL":
                raise StageReadError("shopware_legacy_manufacturer_mismatch")
            if resource is Resource.UNIT and reference.get("shortCode") != measure.unit_code:
                raise StageReadError("shopware_approved_unit_code_mismatch")
            if resource is Resource.TAX:
                rate = reference.get("taxRate")
                if type(rate) not in (int, float) or Decimal(str(rate)) != mappings.expected_tax_rate:
                    raise StageReadError("shopware_scalar_tax_rate_mismatch")
            if resource is Resource.DELIVERY_TIME and (
                type(reference.get("min")) is not int or type(reference.get("max")) is not int
                or (reference["min"], reference["max"], reference.get("unit")) !=
                   (mappings.delivery_min, mappings.delivery_max, mappings.delivery_unit)
            ):
                raise StageReadError("shopware_scalar_delivery_semantics_mismatch")
        if (
            _exact_product_http(pilot, bearer) is not None
            or _search_total(bearer, Resource.PRODUCT, field="productNumber", value=pilot.article)
            or any(_search_total(bearer, Resource.PRODUCT, field="ean", value=ean)
                   for ean in _equivalent_eans(pilot.ean))
        ):
            raise StageReadError("shopware_inactive_scalar_create_exact_absence_unverified")
        records = _reserve(pilot, payload, approved_policy_digest=approved_policy_digest,
                           approved_recipe_digest=approved_recipe_digest, storefront_keys=storefront_keys)
        try:
            _exact_product_http(pilot, bearer, payload=payload)
            actual = _exact_product_http(pilot, bearer)
            visibility = _search_total(bearer, Resource.VISIBILITY, field="productId", value=pilot.product_id)
            if not verified_scalar_readback(expected, actual, visibility_total=visibility):
                raise StageReadError("shopware_scalar_readback_unverified")
        except StageReadError:
            _terminal(records, state="unknown", error="shopware_inactive_scalar_outcome_unknown",
                      response={"owner_policy_digest": approved_policy_digest, "owner_recipe_digest": approved_recipe_digest,
                                "storefront_keys": list(storefront_keys)})
            raise StageReadError("shopware_inactive_scalar_outcome_unknown") from None
        _terminal(records, state="completed", response={
            "phase": "inactive_scalar_confirmed", "product_id": pilot.product_id,
            "association_progress": dict.fromkeys(_DEFERRED, "pending"),
            "owner_policy_digest": approved_policy_digest, "owner_recipe_digest": approved_recipe_digest,
            "storefront_keys": list(storefront_keys), "activation_allowed": False,
        })
        return InactiveScalarCreateResult(pilot.product_id)


def _terminal(records, *, state: str, response: dict | None = None, error: str = "") -> None:
    """One atomic commit for all product/article/EAN identity claims."""
    from django.db import transaction
    from database.models import IdempotencyRecord
    with transaction.atomic(durable=True):
        changed = IdempotencyRecord.objects.filter(
            pk__in=[record.pk for record in records], state="processing",
        ).update(state=state, error_code=error, response_payload=response or {})
        if changed != len(records):
            raise StageReadError("shopware_scalar_terminal_evidence_unverified")


def reconcile_inactive_scalar(
    *, pilot: LocalizedPilot, read_credential: StageReadCredentials, mappings: ScalarCreateMappings,
    manufacturer_number: str, price: ApprovedPrice, stock: int, content: LocalizedContent, approved_policy_digest: str, approved_recipe_digest: str,
    storefront_keys: tuple[str, ...], measure: ApprovedLegacyMeasure, legacy_uvp: ApprovedPrice,
) -> InactiveScalarCreateResult:
    """Only exact current Stage evidence may resolve an ambiguous durable claim."""
    from django.db import transaction
    from database.models import IdempotencyRecord

    keys = (f"product:{pilot.product_id}", f"article:{pilot.article.casefold()}", f"ean:{pilot.ean.zfill(14)}")
    scope = "shopware.stage.jv.inactive.scalar.once"
    if not transaction.get_autocommit() or not all(
        isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value)
        for value in (approved_policy_digest, approved_recipe_digest)
    ):
        raise StageReadError("shopware_scalar_reconciliation_unavailable")
    reader = ShopwareStageReader(read_credential, enabled=True)
    current = list(IdempotencyRecord.objects.filter(scope=scope, idem_key__in=keys, state__in=("processing", "unknown")))
    if len(current) != 3:
        raise StageReadError("shopware_scalar_no_pending_reconciliation")
    target, = read_stage_site_targets(reader, {pilot.site_key: pilot.domain})
    if (target.locale_code, target.currency_code) != (pilot.locale_code, pilot.currency_code):
        raise StageReadError("shopware_scalar_locale_currency_mismatch")
    expected = build_inactive_scalar_body(
        pilot=pilot, target=target.binding.target, mappings=mappings, manufacturer_number=manufacturer_number,
        price=price, stock=stock, content=content, measure=measure, legacy_uvp=legacy_uvp,
    )
    digest = hashlib.sha256(_exact_json(expected).encode("utf-8")).hexdigest()
    if any(record.request_hash != digest or record.response_payload.get("owner_policy_digest") != approved_policy_digest
           or record.response_payload.get("owner_recipe_digest") != approved_recipe_digest
           or record.response_payload.get("storefront_keys") != list(storefront_keys)
           for record in current):
        raise StageReadError("shopware_scalar_reconciliation_fingerprint_mismatch")
    bearer = reader._token()
    actual = _exact_product_http(pilot, bearer)
    if actual is None or not verified_scalar_readback(
        expected, actual, visibility_total=_search_total(bearer, Resource.VISIBILITY, field="productId", value=pilot.product_id),
    ):
        raise StageReadError("shopware_scalar_outcome_still_unknown")
    with transaction.atomic(durable=True):
        changed = IdempotencyRecord.objects.filter(
            scope=scope, idem_key__in=keys, request_hash=digest, state__in=("processing", "unknown"),
            response_payload__owner_policy_digest=approved_policy_digest,
            response_payload__owner_recipe_digest=approved_recipe_digest,
        ).update(state="completed", error_code="", response_payload={
            "phase": "inactive_scalar_confirmed", "product_id": pilot.product_id,
            "association_progress": dict.fromkeys(_DEFERRED, "pending"),
            "owner_policy_digest": approved_policy_digest, "owner_recipe_digest": approved_recipe_digest,
            "storefront_keys": list(storefront_keys), "activation_allowed": False,
        })
        if changed != 3:
            raise StageReadError("shopware_scalar_reconciliation_claim_changed")
    return InactiveScalarCreateResult(pilot.product_id)
