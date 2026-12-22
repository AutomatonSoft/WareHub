"""Durable Stage evidence of possible non-TEMU remote barcode ownership."""
import os
from dataclasses import dataclass
from datetime import UTC, datetime

from django.db import OperationalError, connection, transaction

from .ean_ownership import canonical_gtin, normalized_ean, protect_catalog_eans

SCOPES = tuple(f"marketplace-barcode-dispatch.{channel}" for channel in ("otto", "ebay", "hood", "kaufland"))


@dataclass(frozen=True)
class StageBarcodePilot:
    kid_id: int
    pool_id: int
    source_ean: str
    target_ean: str


def parse_stage_barcode_pilot(env):
    kid = env.get("WAREHUB_TEMU_V16_KID_ID", "")
    pool = env.get("WAREHUB_TEMU_V16_POOL_ID", "")
    source = env.get("WAREHUB_TEMU_V16_SOURCE_EAN", "")
    target = env.get("WAREHUB_TEMU_V16_POOL_EAN", "")
    if any(not value.isascii() or not value.isdecimal() or not 1 <= len(value) <= 19
           or not 0 < int(value) < 2**63 or str(int(value)) != value for value in (kid, pool)):
        raise ValueError("Exact Stage KID and official pool row are required")
    if len(source) != 13 or len(target) != 13 or not canonical_gtin(source) or not canonical_gtin(target) or source == target:
        raise ValueError("Exact distinct source and official target EAN-13 are required")
    return StageBarcodePilot(int(kid), int(pool), source, target)


def bounded_stage_lock_wait():
    if connection.vendor != "postgresql":
        raise ValueError("PostgreSQL Stage barcode locking is required")
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL lock_timeout = '750ms'")


def is_lock_timeout(exc):
    cause = exc.__cause__
    return getattr(cause, "sqlstate", None) == "55P03" or getattr(cause, "pgcode", None) == "55P03"


def ebay_inventory_barcodes(item):
    product = item.get("product")
    if not isinstance(product, dict):
        return ()
    # Actual Sell Inventory wire fields, not seller SKU, MPN or source_ean.
    barcodes = []
    for fields in (product, product.get("aspects")):
        if not isinstance(fields, dict):
            continue
        for name, values in fields.items():
            if not isinstance(name, str) or name.strip().casefold() not in {"ean", "gtin", "upc", "isbn"}:
                continue
            barcodes.extend(values if isinstance(values, list) else (values,))
    return tuple(value for value in barcodes if type(value) in (str, int))


def reserve_outbound_barcodes(scope, values):
    if os.getenv("APP_ENV") != "stage":
        return
    if scope not in SCOPES:
        raise ValueError("Unknown non-TEMU barcode dispatch scope")
    keys = sorted({gtin for value in values if type(value) in (str, int)
                   and (gtin := canonical_gtin(normalized_ean(value))) is not None})
    if not keys:
        return
    from .models import IdempotencyRecord, TemuEanAllocation

    target_eans = [key[-13:] for key in keys if key.startswith("0")]
    proof = (TemuEanAllocation.objects.filter(temu_ean__in=target_eans)
             .values("temu_ean", "kid_id", "kid__kid_number").first()) if target_eans else None
    if proof:
        # Enforced even if the pilot policy or flags were disabled after use.
        # Proofs are not released. This path needs no acquisition to deny:
        # the exact authorized owner can never be a legacy outbound writer.
        from .ean_ownership import EanOwnershipConflict
        raise EanOwnershipConflict(proof["temu_ean"], proof["kid_id"], proof["kid__kid_number"])

    if os.getenv("WAREHUB_TEMU_V16_BARCODE_GUARD_ENABLED") != "1":
        return
    pilot = parse_stage_barcode_pilot(os.environ)
    key = canonical_gtin(pilot.target_ean)
    if key not in keys:
        return
    # Only an exact pilot target can add durable evidence. Re-enabling or
    # changing the pin requires a coordinated drain, never a live toggle.
    if not transaction.get_autocommit():
        raise ValueError("A durable barcode dispatch reservation is required")
    try:
        with transaction.atomic(durable=True):
            bounded_stage_lock_wait()
            with protect_catalog_eans(key):
                IdempotencyRecord.objects.get_or_create(
                    scope=scope, idem_key=f"ean:{key}",
                    defaults={"request_hash": "", "state": "barcode_held",
                              "expires_at": datetime(9999, 1, 1, tzinfo=UTC)},
                )
    except OperationalError as exc:
        if is_lock_timeout(exc):
            raise ValueError("Barcode lock unavailable") from None
        raise
    # No outcome inference, auto-release or additional marketplace retry.
