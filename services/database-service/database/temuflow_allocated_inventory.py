"""Network-private Stage allocation snapshot, never a browser entry point."""
import os
import re
from hmac import compare_digest
from pathlib import Path

from django.db import DatabaseError, OperationalError, connection, transaction
from rest_framework.response import Response
from rest_framework.views import APIView

from .ean_ownership import assert_temu_ean_available, normalized_ean
from .models import EANPool, Ean, Kid, ProductAttributes, TemuEanAllocation
from .marketplace_barcode_dispatch import bounded_stage_lock_wait, is_lock_timeout, parse_stage_barcode_pilot
from .temuflow_ean_allocation import _assert_pool_ownership, _has_catalog_or_usage_alias, _target_is_distinct, allocate_warehub_temu_gtin, canonical_gtin, observe_pinned_allocation_eligibility
from .temuflow_views import TemuflowServicePermission


class TemuAllocatedInventoryAPIView(APIView):
    permission_classes = [TemuflowServicePermission]

    def _authorized(self, request, kid, *, existing_only=False):
        if os.getenv("APP_ENV") != "stage":
            return False
        read_only = os.getenv("WAREHUB_TEMU_V16_ALLOCATED_READ_ONLY_ENABLED", "0")
        if read_only == "1":
            # Resume an already allocated intent without reopening any allocator
            # or permanent-test gate. The existing snapshot still verifies the
            # exact persisted allocation, reservation, identity and stock.
            if not existing_only or any(os.getenv(flag, "0") != "0" for flag in (
                "WAREHUB_TEMU_EAN_ALLOCATOR_ENABLED",
                "WAREHUB_TEMU_V16_BARCODE_GUARD_ENABLED",
                "WAREHUB_TEMU_PERMANENT_HELD_TEST_ENABLED",
            )):
                return False
            try:
                if parse_stage_barcode_pilot(os.environ).kid_id != kid:
                    return False
            except ValueError:
                return False
        elif (read_only != "0" or os.getenv("WAREHUB_TEMU_EAN_ALLOCATOR_ENABLED") != "1"
                or os.getenv("WAREHUB_TEMU_V16_BARCODE_GUARD_ENABLED") != "1"):
            return False
        # Same one-item owner boundary as the orchestrator; never accept a browser-supplied pin.
        if os.getenv("WAREHUB_TEMU_V16_KID_ID") != str(kid):
            return False
        token_path = os.getenv("TEMUFLOW_JV_ELIGIBILITY_TOKEN_FILE", "")
        received = request.headers.get("X-WareHub-TEMUFlow-Eligibility-Token", "")
        try:
            with Path(token_path).open("r", encoding="ascii") as secret:
                expected = secret.read(130).strip()
        except (OSError, ValueError):
            return False
        return bool(re.fullmatch(r"[A-Za-z0-9_-]{32,128}", expected)
                    and re.fullmatch(r"[A-Za-z0-9_-]{32,128}", received) and compare_digest(expected, received))

    @staticmethod
    def _snapshot(kid, proof):
        pilot = parse_stage_barcode_pilot(os.environ)
        if (kid, proof.pool_id, proof.source_ean, proof.temu_ean) != (
            pilot.kid_id, pilot.pool_id, pilot.source_ean, pilot.target_ean,
        ):
            raise ValueError("Allocation snapshot no longer matches the exact approved pin")
        row = Ean.objects.select_for_update().get(kid_id=kid)
        attrs = ProductAttributes.objects.select_for_update().get(kid_id=kid)
        pool = EANPool.objects.select_for_update().get(pk=proof.pool_id)
        if (normalized_ean(row.main_ean_jv) != proof.source_ean
                or normalized_ean(row.temu) != proof.temu_ean or pool.ean != proof.temu_ean
                or pool.reserved_by != f"warehub:temu_jv:kid:{kid}" or pool.status not in ("reserved", "used")
                or type(attrs.quantity) is not int or not 0 < attrs.quantity <= 10_000_000):
            raise ValueError("Allocation snapshot no longer matches inventory")
        if not _target_is_distinct(row, canonical_gtin(proof.temu_ean)):
            raise ValueError("Target is no longer distinct")
        assert_temu_ean_available(proof.source_ean, kid_id=kid)
        _assert_pool_ownership(proof.temu_ean, kid_id=kid)
        if _has_catalog_or_usage_alias(proof.temu_ean):
            raise ValueError("Allocated TEMU identity has a legacy catalogue conflict")
        return Response({
            "schema": "warehub-temu-inventory-v2", "kid_id": kid, "account": "JV",
            "available_quantity": attrs.quantity, "eans": sorted({proof.source_ean, proof.temu_ean}),
            "allocation": {"source_ean": proof.source_ean, "temu_ean": proof.temu_ean,
                           "temu_allocation_id": str(proof.pk)},
        }, headers={"Cache-Control": "no-store"})

    @transaction.atomic
    def post(self, request, pk):
        if not self._authorized(request, pk):
            return Response({"code": "TEMU_V16_ALLOCATION_DISABLED"}, status=403)
        if not isinstance(request.data, dict) or set(request.data) not in (
                {"source_ean"}, {"source_ean", "expected_quantity", "expected_pool_id", "expected_target_ean"}):
            return Response({"code": "TEMU_V16_SOURCE_INVALID"}, status=422)
        expected = request.data.get("expected_quantity")
        expected_pool = request.data.get("expected_pool_id")
        expected_target = request.data.get("expected_target_ean")
        if "expected_quantity" in request.data and (type(expected) is not int or expected != 1
                or type(expected_pool) is not int or not 0 < expected_pool < 2**63
                or type(expected_target) is not str or not re.fullmatch(r"[0-9]{13}", expected_target)):
            return Response({"code": "TEMU_V16_SOURCE_INVALID"}, status=422)
        try:
            with transaction.atomic():
                kwargs = {"expected_quantity": expected, "expected_pool_id": expected_pool,
                          "expected_target_ean": expected_target} if "expected_quantity" in request.data else {}
                proof = allocate_warehub_temu_gtin(kid_id=pk, source_ean=request.data["source_ean"], **kwargs)
                return self._snapshot(pk, proof)
        except OperationalError as exc:
            if is_lock_timeout(exc):
                return Response({"code": "TEMU_V16_ALLOCATION_LOCK_UNAVAILABLE"}, status=503)
            raise
        except (ValueError, Ean.DoesNotExist, ProductAttributes.DoesNotExist):
            return Response({"code": "TEMU_V16_ALLOCATION_UNVERIFIED"}, status=409)

    @transaction.atomic
    def get(self, request, pk):
        if not self._authorized(request, pk, existing_only=True):
            return Response({"code": "TEMU_V16_ALLOCATION_DISABLED"}, status=403)
        try:
            with transaction.atomic():
                bounded_stage_lock_wait()
                if not Kid.objects.select_for_update().filter(pk=pk, account="JV", archived=False).first():
                    raise ValueError
                proof = TemuEanAllocation.objects.select_for_update().get(kid_id=pk)
                return self._snapshot(pk, proof)
        except OperationalError as exc:
            if is_lock_timeout(exc):
                return Response({"code": "TEMU_V16_ALLOCATION_LOCK_UNAVAILABLE"}, status=503)
            raise
        except (ValueError, TemuEanAllocation.DoesNotExist, Ean.DoesNotExist, ProductAttributes.DoesNotExist):
            return Response({"code": "TEMU_V16_ALLOCATION_UNVERIFIED"}, status=409)


class TemuAllocationEligibilityAPIView(TemuAllocatedInventoryAPIView):
    """Private service-only no-allocation preview; never use as a reservation."""
    http_method_names = ["get", "head"]

    def get(self, request, pk):
        headers = {"Cache-Control": "no-store"}
        if not self._authorized(request, pk):
            return Response({"eligible": False}, headers=headers)
        values = request.query_params.getlist("source_ean")
        if len(values) != 1 or not re.fullmatch(r"[0-9]{13}", values[0]):
            return Response({"eligible": False}, headers=headers)
        try:
            if connection.vendor != "postgresql" or connection.in_atomic_block:
                return Response({"eligible": False}, headers=headers)
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                    cursor.execute("SET LOCAL statement_timeout = '1500ms'")
                eligible = observe_pinned_allocation_eligibility(kid_id=pk, source_ean=values[0])
        except (DatabaseError, ValueError):
            eligible = False
        return Response({"eligible": eligible}, headers=headers)
