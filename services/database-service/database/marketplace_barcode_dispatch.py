"""Durable Stage evidence of possible non-TEMU remote barcode ownership."""
import os
from datetime import UTC, datetime

from django.db import transaction

from .ean_ownership import canonical_gtin, normalized_ean, protect_catalog_eans

SCOPES = tuple(f"marketplace-barcode-dispatch.{channel}" for channel in ("otto", "ebay", "hood", "kaufland"))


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
    from .models import IdempotencyRecord

    # Exiting a savepoint would not make evidence durable prior to HTTP.
    if not transaction.get_autocommit():
        raise ValueError("A durable barcode dispatch reservation is required")
    with transaction.atomic(durable=True), protect_catalog_eans(*keys):
        for key in keys:
            IdempotencyRecord.objects.get_or_create(
                scope=scope, idem_key=f"ean:{key}",
                defaults={"request_hash": "", "state": "barcode_held",
                          "expires_at": datetime(9999, 1, 1, tzinfo=UTC)},
            )
    # No outcome inference, auto-release or additional marketplace retry.
    # Ambiguous failures remain occupied for TEMU, while ordinary updates
    # on these same other-marketplace barcodes retain their legacy behaviour.
