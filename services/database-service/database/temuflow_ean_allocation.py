"""Source-only Stage allocation; trusted employee admission must run before calling."""
import os

from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Trim
from django.utils import timezone

from .ean_ownership import EanOwnershipConflict, assert_ean_available, canonical_gtin, ean_fields, gtin_aliases, normalized_ean, serialize_ean_ownership, unassigned_pool_items
from catalog_core.models import ImportedProduct
from hood_service.models import HoodApiResponseJV, HoodApiResponseXL, HoodProductSnapshot
from kaufland.models import KauflandPublication, Product as KauflandCatalogProduct
from otto_service.models import OttoProductJV, OttoProductXL, OttoPublication

from .marketplace_barcode_dispatch import SCOPES

from .models import EANPool, EANUsage, Ean, EanStatus, EbayListing, IdempotencyRecord, Kid, ProductAttributes, TemuEanAllocation


class _PoolAliasCommitted(ValueError):
    pass


def _target_is_distinct(row, target):
    return all(canonical_gtin(normalized_ean(getattr(row, field))) != target
               for field in ean_fields(Ean) if field != "temu")


def _assert_pool_ownership(value, *, kid_id=None):
    assert_ean_available(value, kid_id=kid_id, all_gtin_aliases=True)


def _has_catalog_or_usage_alias(value):
    aliases = gtin_aliases(value)
    # Check both barcode columns, including historical untrimmed entries.
    catalog = ImportedProduct.all_objects.annotate(
        barcode=Trim("ean"), source_barcode=Trim("source_ean_field"),
    ).filter(Q(barcode__in=aliases) | Q(source_barcode__in=aliases))
    usage = EANUsage.objects.annotate(barcode=Trim("ean__ean")).filter(barcode__in=aliases)
    remote_claim = IdempotencyRecord.objects.filter(
        scope__in=(*SCOPES, "shopware.stage.jv.inactive.scalar.once"),
        idem_key=f"ean:{canonical_gtin(value)}",
    )
    if catalog.exists() or usage.exists() or remote_claim.exists():
        return True
    if any(model.objects.annotate(barcode=Trim("ean")).filter(barcode__in=aliases).exists()
           for model in (OttoPublication, OttoProductJV, OttoProductXL, HoodApiResponseJV,
                         HoodApiResponseXL, HoodProductSnapshot, KauflandPublication, KauflandCatalogProduct)):
        return True
    listing_match = Q(source_barcode__in=aliases)
    for alias in aliases:
        listing_match |= Q(legacy_ean_to_variation_sku__has_key=alias)
    return EbayListing.objects.annotate(source_barcode=Trim("source_ean")).filter(listing_match).exists()


@transaction.atomic
def allocate_warehub_temu_gtin(*, kid_id, source_ean):
    """One atomic reservation and stable replay; no publish status mutation."""
    if os.getenv("APP_ENV") != "stage" or os.getenv("WAREHUB_TEMU_EAN_ALLOCATOR_ENABLED") != "1":
        raise ValueError("TEMU EAN allocation is disabled")
    if type(kid_id) is not int or not 0 < kid_id < 2**63:
        raise ValueError("Invalid KID")
    source = canonical_gtin(source_ean)
    if source is None or len(source_ean) != 13:
        raise ValueError("Exact source JV EAN-13 is required")
    kid = Kid.objects.select_for_update().filter(pk=kid_id, account="JV", archived=False).first()
    row = Ean.objects.select_for_update().filter(kid_id=kid_id).first() if kid else None
    if row is None or canonical_gtin(normalized_ean(row.main_ean_jv)) != source:
        raise ValueError("Exact owned JV source EAN not found")
    attrs = ProductAttributes.objects.select_for_update().filter(kid_id=kid_id).first()
    if attrs is None or type(attrs.quantity) is not int or not 0 < attrs.quantity <= 10_000_000:
        raise ValueError("Authoritative available stock is not confirmed")

    reservation = f"warehub:temu_jv:kid:{kid_id}"
    existing = TemuEanAllocation.objects.select_for_update().filter(kid_id=kid_id).first()
    if existing is not None:
        pool = EANPool.objects.select_for_update().get(pk=existing.pool_id)
        if (existing.source_ean != source_ean or existing.temu_ean != pool.ean
                or existing.temu_ean != normalized_ean(row.temu) or pool.reserved_by != reservation
                or pool.status not in ("reserved", "used") or not _target_is_distinct(row, canonical_gtin(pool.ean))):
            raise ValueError("Existing TEMU allocation no longer matches the exact source")
        _assert_pool_ownership(existing.temu_ean, kid_id=kid_id)
        if _has_catalog_or_usage_alias(existing.temu_ean):
            raise ValueError("Allocated TEMU identity has a legacy catalogue conflict")
        return existing
    if str(row.temu or "").strip() or EanStatus.objects.select_for_update().filter(ean_id=kid_id, temu=True).exists():
        raise ValueError("Existing TEMU identity requires independent reconciliation")

    # Only official imported WareHub pool rows. Invalid or already-owned
    # aliases remain untouched; a bounded search can safely fail closed.
    pool_rows = unassigned_pool_items(EANPool.objects.select_for_update(skip_locked=True)).filter(
        status="free", ean__regex=r"^[0-9]{13}$"
    ).order_by("ean", "id")[:32]
    for item in pool_rows:
        target = canonical_gtin(item.ean)
        if target is None or target == source or not _target_is_distinct(row, target):
            continue
        try:
            with serialize_ean_ownership([item.ean]):
                _assert_pool_ownership(item.ean)
                # A generic reservation may win the same slot without an Ean
                # row yet. Observe it without locking sibling pool rows.
                if (_has_catalog_or_usage_alias(item.ean) or EANPool.objects.annotate(bare_ean=Trim("ean")).filter(bare_ean__in=gtin_aliases(item.ean))
                        .exclude(pk=item.pk).exclude(status="free").exists()):
                    raise _PoolAliasCommitted
                item.status, item.reserved_by, item.reserved_at = "reserved", reservation, timezone.now()
                item.save(update_fields=["status", "reserved_by", "reserved_at", "updated_at"])
                row.temu = item.ean
                row.save(update_fields=["temu"])
                return TemuEanAllocation.objects.create(kid=kid, pool=item, source_ean=source_ean, temu_ean=item.ean)
        except (EanOwnershipConflict, _PoolAliasCommitted):
            continue
    raise ValueError("No distinct official TEMU EAN was found in the bounded pool selection")
