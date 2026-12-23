"""Source-only Stage allocation; trusted employee admission must run before calling."""
import os

from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Trim
from django.utils import timezone

from .ean_ownership import EanOwnershipConflict, assert_ean_available, assert_temu_ean_available, canonical_gtin, ean_fields, gtin_aliases, normalized_ean, observe_ean_availability, serialize_ean_ownership
from catalog_core.models import ImportedProduct
from hood_service.models import HoodApiResponseJV, HoodApiResponseXL, HoodProductSnapshot
from kaufland.models import KauflandPublication, Product as KauflandCatalogProduct
from otto_service.models import OttoProductJV, OttoProductXL, OttoPublication

from .marketplace_barcode_dispatch import SCOPES, bounded_stage_lock_wait, parse_stage_barcode_pilot

from .models import EANPool, EANUsage, Ean, EanStatus, EbayListing, IdempotencyRecord, Kid, ProductAttributes, TemuEanAllocation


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


def _approved_pilot(kid_id, source_ean):
    if (os.getenv("APP_ENV") != "stage" or os.getenv("WAREHUB_TEMU_EAN_ALLOCATOR_ENABLED") != "1"
            or os.getenv("WAREHUB_TEMU_V16_BARCODE_GUARD_ENABLED") != "1"):
        raise ValueError("TEMU EAN allocation is disabled")
    pilot = parse_stage_barcode_pilot(os.environ)
    if type(kid_id) is not int or kid_id != pilot.kid_id or source_ean != pilot.source_ean:
        raise ValueError("Exact approved KID and source EAN are required")
    return pilot


def _allocation_inputs(pilot, *, lock_rows):
    def query(model):
        return model.objects.select_for_update() if lock_rows else model.objects

    kid_id = pilot.kid_id
    kid = query(Kid).filter(pk=kid_id, account="JV", archived=False).first()
    row = query(Ean).filter(kid_id=kid_id).first() if kid else None
    if row is None or normalized_ean(row.main_ean_jv) != pilot.source_ean:
        raise ValueError("Exact owned JV source EAN not found")
    attrs = query(ProductAttributes).filter(kid_id=kid_id).first()
    if attrs is None or type(attrs.quantity) is not int or not 0 < attrs.quantity <= 10_000_000:
        raise ValueError("Authoritative available stock is not confirmed")
    proof = query(TemuEanAllocation).filter(kid_id=kid_id).first()
    pool = query(EANPool).filter(pk=pilot.pool_id, ean=pilot.target_ean).first()
    if pool is None or not _target_is_distinct(row, canonical_gtin(pilot.target_ean)):
        raise ValueError("Exact approved distinct pool entry is not available")
    if proof is None and (pool.status != "free" or pool.reserved_by or str(row.temu or "").strip()
                          or query(EanStatus).filter(ean_id=kid_id, temu=True).exists()):
        raise ValueError("Existing TEMU identity requires independent reconciliation")
    return row, attrs, proof, pool


def _validate_allocation(pilot, row, proof, pool, *, check):
    kid_id = pilot.kid_id
    # An authoritative KID may retain a legacy/shared source barcode. It
    # is not the TEMU publication identity, so other catalogue owners do
    # not prevent allocation. An allocated TEMU barcode still cannot be
    # used as another KID's source. The caller holds both GTIN locks on write.
    assert_temu_ean_available(pilot.source_ean, kid_id=kid_id)
    check(pilot.target_ean, kid_id=kid_id if proof else None)
    aliases_in_use = (EANPool.objects.annotate(bare_ean=Trim("ean"))
                      .filter(bare_ean__in=gtin_aliases(pilot.target_ean))
                      .exclude(pk=pool.pk).exclude(status="free").exists())
    if aliases_in_use or _has_catalog_or_usage_alias(pilot.target_ean):
        raise ValueError("Approved TEMU identity is not clear of legacy aliases")
    if proof is not None and (proof.pool_id != pilot.pool_id or proof.source_ean != pilot.source_ean
            or proof.temu_ean != pilot.target_ean or normalized_ean(row.temu) != pilot.target_ean
            or pool.reserved_by != f"warehub:temu_jv:kid:{kid_id}" or pool.status not in ("reserved", "used")):
        raise ValueError("Existing TEMU allocation no longer matches the exact approved pool row")


def observe_pinned_allocation_eligibility(*, kid_id, source_ean):
    """Check a free pinned row or an exact existing proof; no row/advisory lock or write."""
    pilot = _approved_pilot(kid_id, source_ean)
    row, _, proof, pool = _allocation_inputs(pilot, lock_rows=False)
    def check(value, *, kid_id):
        observe_ean_availability(value, kid_id=kid_id, all_gtin_aliases=True)
    _validate_allocation(pilot, row, proof, pool, check=check)
    return True


def check_held_test_quantity(pilot, available, expected, *, expected_pool_id=None, expected_target_ean=None, env):
    """Only the exact separately enabled held-test may request locked stock=1."""
    # When the separate exact test gate is on, even the legacy private POST
    # must not reserve this KID without the expected locked quantity.
    if all(value is None for value in (expected, expected_pool_id, expected_target_ean)) \
            and env.get("WAREHUB_TEMU_PERMANENT_HELD_TEST_ENABLED") != "1":
        return
    if (env.get("APP_ENV") != "stage"
            or env.get("WAREHUB_TEMU_PERMANENT_HELD_TEST_ENABLED") != "1"
            or pilot.kid_id != 4510 or pilot.source_ean != "4062292005305"
            or type(expected) is not int or expected != 1
            or type(expected_pool_id) is not int or expected_pool_id != pilot.pool_id
            or type(expected_target_ean) is not str or expected_target_ean != pilot.target_ean
            or type(available) is not int or available != expected):
        raise ValueError("Exact held-test stock is not confirmed")


@transaction.atomic
def allocate_warehub_temu_gtin(*, kid_id, source_ean, expected_quantity=None,
                               expected_pool_id=None, expected_target_ean=None):
    """One atomic reservation and stable replay; no publish status mutation."""
    pilot = _approved_pilot(kid_id, source_ean)
    bounded_stage_lock_wait()
    row, attrs, proof, pool = _allocation_inputs(pilot, lock_rows=True)
    # ProductAttributes is locked above; reject before the permanent EAN reservation.
    check_held_test_quantity(pilot, attrs.quantity, expected_quantity, expected_pool_id=expected_pool_id,
                             expected_target_ean=expected_target_ean, env=os.environ)
    with serialize_ean_ownership([pilot.source_ean, pilot.target_ean]):
        _validate_allocation(pilot, row, proof, pool, check=_assert_pool_ownership)
        if proof is not None:
            return proof
        pool.status, pool.reserved_by, pool.reserved_at = "reserved", f"warehub:temu_jv:kid:{kid_id}", timezone.now()
        pool.save(update_fields=["status", "reserved_by", "reserved_at", "updated_at"])
        row.temu = pool.ean
        row.save(update_fields=["temu"])
        return TemuEanAllocation.objects.create(kid_id=kid_id, pool=pool, source_ean=source_ean, temu_ean=pool.ean)
