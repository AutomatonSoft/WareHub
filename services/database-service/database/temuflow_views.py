from django.shortcuts import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Ean, Kid, ProductAttributes, StatusProductInStock
from .permissions import SessionRolePermission


class TemuflowServicePermission(SessionRolePermission):
    def has_permission(self, request, view):
        return self._is_allowed_service_request(request)


class TemuflowInventoryAPIView(APIView):
    permission_classes = [TemuflowServicePermission]

    def get(self, request, pk):
        kid = get_object_or_404(Kid, pk=pk)
        attributes = ProductAttributes.objects.filter(kid_id=pk).values("quantity").first() or {}
        eans = Ean.objects.filter(kid_id=pk).values("temu", "main_ean_jv", "main_ean_xl", "jv", "xl").first() or {}
        unavailable = (
            kid.archived
            or str(kid.place or "").strip().startswith("-")
            or kid.in_transit
            or kid.stock_status == StatusProductInStock.OUT
            or attributes.get("quantity") == 0
        )
        return Response({
            "kid_id": kid.pk,
            "eans": list(dict.fromkeys(value for value in eans.values() if value)),
            "recorded_quantity": attributes.get("quantity"),
            "available_quantity": 0 if unavailable else None,
        })
