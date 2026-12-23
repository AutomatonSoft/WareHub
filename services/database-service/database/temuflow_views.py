import os

from django.shortcuts import get_object_or_404
from rest_framework.response import Response
from rest_framework.exceptions import NotFound
from rest_framework.views import APIView

from .models import Ean, Kid, ProductAttributes
from .permissions import SessionRolePermission
from .place_rules import place_sign


class TemuflowServicePermission(SessionRolePermission):
    def has_permission(self, request, view):
        return self._is_allowed_service_request(request)


class TemuflowInventoryAPIView(APIView):
    permission_classes = [TemuflowServicePermission]

    def get(self, request, pk):
        kid = get_object_or_404(Kid, pk=pk)
        attributes = ProductAttributes.objects.filter(kid_id=pk).values("quantity").first() or {}
        eans = Ean.objects.filter(kid_id=pk).values("temu", "main_ean_jv", "main_ean_xl", "jv", "xl").first() or {}
        quantity = attributes.get("quantity")
        return Response({
            "kid_id": kid.pk,
            "eans": list(dict.fromkeys(value for value in eans.values() if value)),
            "recorded_quantity": quantity,
            "available_quantity": quantity,
        })


class TemuflowInventorySnapshotAPIView(APIView):
    """Single SELECT across the inventory tables: no cross-statement drift."""

    permission_classes = [TemuflowServicePermission]
    _EAN_FIELDS = ("temu", "main_ean_jv", "main_ean_xl", "jv", "xl")

    def get(self, request, pk):
        ean_fields = [f"ean__{name}" for name in self._EAN_FIELDS]
        row = get_object_or_404(
            Kid.objects.values("pk", "account", "product_attributes__quantity", *ean_fields), pk=pk,
        )
        return Response({
            "schema": "warehub-inventory-v1",
            "kid_id": row["pk"],
            "account": row["account"],
            "eans": sorted({row[name].strip() for name in ean_fields if row[name] and row[name].strip()}),
            "available_quantity": row["product_attributes__quantity"],
        }, headers={"Cache-Control": "no-store"})


class TemuflowAuthoringContextAPIView(APIView):
    """Only the exact current JV KID and its main source EAN, no allocation."""

    permission_classes = [TemuflowServicePermission]

    def get(self, request, pk):
        if os.getenv("APP_ENV") != "stage":
            raise NotFound()
        row = get_object_or_404(
            Kid.objects.filter(account="JV", archived=False).values("pk", "account", "place", "ean__main_ean_jv"),
            pk=pk,
        )
        if place_sign(row["place"]) < 0:
            raise NotFound()
        return Response({"kid_id": row["pk"], "account": row["account"],
                         "source_ean": (row["ean__main_ean_jv"] or "").strip()},
                        headers={"Cache-Control": "no-store"})
