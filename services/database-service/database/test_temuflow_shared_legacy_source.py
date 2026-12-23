"""Database integration regression: legacy source sharing, unique TEMU targets."""
import os
from contextlib import contextmanager
from unittest import skipUnless

from django.db import connection
from django.test import TestCase

from .ean_ownership import EanOwnershipConflict
from .models import EANPool, Ean, Kid, ProductAttributes, TemuEanAllocation
from .temuflow_ean_allocation import (
    allocate_warehub_temu_gtin,
    observe_pinned_allocation_eligibility,
)


def ean13(prefix):
    return prefix + str(-sum(int(n) * (1 if i % 2 == 0 else 3)
                           for i, n in enumerate(prefix)) % 10)


@contextmanager
def stage_pin(kid, pool, source):
    values = {
        "APP_ENV": "stage",
        "WAREHUB_TEMU_EAN_ALLOCATOR_ENABLED": "1",
        "WAREHUB_TEMU_V16_BARCODE_GUARD_ENABLED": "1",
        "WAREHUB_TEMU_V16_KID_ID": str(kid.pk),
        "WAREHUB_TEMU_V16_POOL_ID": str(pool.pk),
        "WAREHUB_TEMU_V16_SOURCE_EAN": source,
        "WAREHUB_TEMU_V16_POOL_EAN": pool.ean,
    }
    previous = {key: os.environ.get(key) for key in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


@skipUnless(connection.vendor == "postgresql", "Requires real PostgreSQL row and GTIN locks")
class TemuSharedLegacySourceTests(TestCase):
    def setUp(self):
        self.source = ean13("406229200530")
        self.a = Kid.objects.create(account="JV", kid_number=["test-a"], place="test-a")
        self.b = Kid.objects.create(account="JV", kid_number=["test-b"], place="test-b")
        # Existing historical rows can share a legacy source; model.save()
        # continues rejecting creation of new shared catalogue ownership.
        Ean.objects.bulk_create([
            Ean(kid=self.a, main_ean_jv=self.source),
            Ean(kid=self.b, main_ean_jv=self.source),
        ])
        ProductAttributes.objects.create(kid=self.a, quantity=1)
        ProductAttributes.objects.create(kid=self.b, quantity=2)
        self.pool_a = EANPool.objects.create(ean=ean13("407148936982"))
        self.pool_b = EANPool.objects.create(ean=ean13("407148936983"))

    def test_shared_source_gets_distinct_targets_and_stable_per_kid_proofs(self):
        with stage_pin(self.a, self.pool_a, self.source):
            self.assertTrue(observe_pinned_allocation_eligibility(
                kid_id=self.a.pk, source_ean=self.source))
            first = allocate_warehub_temu_gtin(kid_id=self.a.pk, source_ean=self.source)
            self.assertEqual(allocate_warehub_temu_gtin(
                kid_id=self.a.pk, source_ean=self.source).pk, first.pk)
        with stage_pin(self.b, self.pool_b, self.source):
            self.assertTrue(observe_pinned_allocation_eligibility(
                kid_id=self.b.pk, source_ean=self.source))
            second = allocate_warehub_temu_gtin(kid_id=self.b.pk, source_ean=self.source)
        self.assertNotEqual(first.pk, second.pk)
        self.assertNotEqual(first.temu_ean, second.temu_ean)
        self.assertEqual(first.source_ean, second.source_ean)
        for kid, pool in ((self.a, self.pool_a), (self.b, self.pool_b)):
            row = Ean.objects.get(kid=kid)
            pool.refresh_from_db()
            self.assertEqual(row.main_ean_jv, self.source)
            self.assertEqual(row.temu, pool.ean)
            self.assertEqual(pool.status, "reserved")
            self.assertEqual(pool.reserved_by, f"warehub:temu_jv:kid:{kid.pk}")

    def test_reserved_target_cannot_be_reused_by_another_kid(self):
        with stage_pin(self.a, self.pool_a, self.source):
            first = allocate_warehub_temu_gtin(kid_id=self.a.pk, source_ean=self.source)
        with stage_pin(self.b, self.pool_a, self.source):
            with self.assertRaises(ValueError):
                observe_pinned_allocation_eligibility(kid_id=self.b.pk, source_ean=self.source)
            with self.assertRaises(ValueError):
                allocate_warehub_temu_gtin(kid_id=self.b.pk, source_ean=self.source)
        self.assertEqual(TemuEanAllocation.objects.count(), 1)
        self.assertEqual(TemuEanAllocation.objects.get(kid=self.a).pk, first.pk)
        self.assertIsNone(Ean.objects.get(kid=self.b).temu)

    def test_other_kid_target_alias_still_blocks(self):
        # Legacy alias expressed as GTIN-14 in another catalogue field.
        Ean.objects.filter(kid=self.b).update(main_ean_xl=self.pool_a.ean.zfill(14))
        with stage_pin(self.a, self.pool_a, self.source):
            with self.assertRaises(EanOwnershipConflict):
                observe_pinned_allocation_eligibility(kid_id=self.a.pk, source_ean=self.source)

    def test_source_cannot_be_other_kid_existing_temu_target(self):
        # An inconsistent historical proof must fail closed, not be ignored.
        third = Kid.objects.create(account="JV", kid_number=["test-c"], place="test-c")
        conflicting_pool = EANPool.objects.create(ean=self.source)
        TemuEanAllocation.objects.create(kid=third, pool=conflicting_pool,
                                         source_ean=self.pool_b.ean, temu_ean=self.source)
        with stage_pin(self.a, self.pool_a, self.source):
            with self.assertRaises(EanOwnershipConflict):
                observe_pinned_allocation_eligibility(kid_id=self.a.pk, source_ean=self.source)
        self.assertEqual(TemuEanAllocation.objects.count(), 1)
        self.pool_a.refresh_from_db()
        self.assertEqual(self.pool_a.status, "free")
