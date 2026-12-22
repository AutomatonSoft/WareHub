from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from database.permissions import SessionRolePermission
from database.inventory_audit_service import record_inventory_change, request_actor
from database.models import Kid
from database.serializers import (
    MarketplaceDeactivateByEANSerializer,
    MarketplaceDeactivateByKidSerializer,
    MarketplaceHoodDeactivateByKidSerializer,
    MarketplaceJVDeactivateByKidSerializer,
    MarketplaceKauflandToggleByKidSerializer,
    MarketplaceXLDeactivateByKidSerializer,
)
from database.marketplace_deactivate_service import (
    deactivate_marketplaces_by_explicit_sites,
    deactivate_hood_by_kid_number,
    deactivate_jv_sofort_by_kid_number,
    deactivate_kaufland_by_kid_number,
    deactivate_otto_by_kid_number,
    deactivate_marketplaces_by_kid_number,
    deactivate_xl_by_kid_number,
    toggle_local_marketplace_statuses_by_kid_number,
)
from jv_services.view_helpers import session_actor


def _record_marketplace_change(request, *, kid_number: str, inactive: bool, channel: str, kid_id: int | None = None) -> None:
    kid = (
        Kid.objects.filter(pk=kid_id).first()
        if kid_id is not None
        else Kid.objects.filter(kid_number__contains=[kid_number]).order_by("id").first()
    )
    if kid is None:
        return
    record_inventory_change(
        kid=kid,
        actor=request_actor(request),
        action="marketplace_deactivated" if inactive else "marketplace_activated",
        metadata={"channel": channel},
    )


class MarketplaceDeactivateByKidAPIView(APIView):
    permission_classes = [SessionRolePermission]

    def post(self, request):
        if isinstance(request.data, dict) and "shopware_stage_toggle" in request.data:
            from jv_services.shopware_stage_toggle_view import apply_shopware_stage_toggle

            return apply_shopware_stage_toggle(request, kind="single")
        actor = session_actor(request)
        body = request.data or {}

        if isinstance(body, dict) and str(body.get("kid_number") or "").strip():
            serializer = MarketplaceDeactivateByKidSerializer(data=body)
            serializer.is_valid(raise_exception=True)
            validated = serializer.validated_data
            result = deactivate_marketplaces_by_kid_number(
                kid_number=str(validated["kid_number"]).strip(),
                kid_id=validated.get("kid_id"),
                inactive=bool(validated.get("inactive", True)),
                actor=actor,
                place=validated.get("place"),
                payloads_by_site_key=validated.get("payloads") or {},
            )
            if 200 <= result["status_code"] < 300:
                _record_marketplace_change(
                    request,
                    kid_number=str(validated["kid_number"]).strip(),
                    kid_id=validated.get("kid_id"),
                    inactive=bool(validated.get("inactive", True)),
                    channel="MARKETPLACES",
                )
            return Response(result["payload"], status=result["status_code"])

        serializer = MarketplaceDeactivateByEANSerializer(data=body)
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data
        result = deactivate_marketplaces_by_explicit_sites(
            ean=str(validated["ean"]).strip(),
            site_keys=validated["site_keys"],
            inactive=bool(validated.get("inactive", True)),
            actor=actor,
            payloads_by_site_key=validated.get("payloads") or {},
        )
        return Response(result["payload"], status=result["status_code"])


class MarketplaceJVDeactivateSofortByKidAPIView(APIView):
    permission_classes = [SessionRolePermission]

    def post(self, request):
        if isinstance(request.data, dict) and "shopware_stage_toggle" in request.data:
            from jv_services.shopware_stage_toggle_view import apply_shopware_stage_toggle

            return apply_shopware_stage_toggle(request, kind="sofort")
        actor = session_actor(request)
        serializer = MarketplaceJVDeactivateByKidSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data
        result = deactivate_jv_sofort_by_kid_number(
            kid_number=str(validated["kid_number"]).strip(),
            kid_id=validated.get("kid_id"),
            inactive=bool(validated.get("inactive", True)),
            actor=actor,
            place=validated.get("place"),
        )
        if 200 <= result["status_code"] < 300:
            _record_marketplace_change(
                request,
                kid_number=str(validated["kid_number"]).strip(),
                kid_id=validated.get("kid_id"),
                inactive=bool(validated.get("inactive", True)),
                channel="JV",
            )
        return Response(result["payload"], status=result["status_code"])


class MarketplaceHoodDeactivateByKidAPIView(APIView):
    permission_classes = [SessionRolePermission]

    def post(self, request):
        actor = session_actor(request)
        serializer = MarketplaceHoodDeactivateByKidSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data
        result = deactivate_hood_by_kid_number(
            kid_number=str(validated["kid_number"]).strip(),
            kid_id=validated.get("kid_id"),
            inactive=bool(validated.get("inactive", True)),
            actor=actor,
            place=validated.get("place"),
        )
        if 200 <= result["status_code"] < 300:
            _record_marketplace_change(
                request,
                kid_number=str(validated["kid_number"]).strip(),
                kid_id=validated.get("kid_id"),
                inactive=bool(validated.get("inactive", True)),
                channel="HOOD",
            )
        return Response(result["payload"], status=result["status_code"])


class MarketplaceXLDeactivateByKidAPIView(APIView):
    permission_classes = [SessionRolePermission]

    def post(self, request):
        actor = session_actor(request)
        serializer = MarketplaceXLDeactivateByKidSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data
        result = deactivate_xl_by_kid_number(
            kid_number=str(validated["kid_number"]).strip(),
            kid_id=validated.get("kid_id"),
            inactive=bool(validated.get("inactive", True)),
            actor=actor,
            place=validated.get("place"),
        )
        if 200 <= result["status_code"] < 300:
            _record_marketplace_change(
                request,
                kid_number=str(validated["kid_number"]).strip(),
                kid_id=validated.get("kid_id"),
                inactive=bool(validated.get("inactive", True)),
                channel="XL",
            )
        return Response(result["payload"], status=result["status_code"])


class MarketplaceKauflandToggleByKidAPIView(APIView):
    permission_classes = [SessionRolePermission]

    def post(self, request):
        actor = session_actor(request)
        serializer = MarketplaceKauflandToggleByKidSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data
        result = deactivate_kaufland_by_kid_number(
            kid_number=str(validated["kid_number"]).strip(),
            kid_id=validated.get("kid_id"),
            inactive=bool(validated.get("inactive", True)),
            actor=actor,
            place=validated.get("place"),
        )
        return Response(result["payload"], status=result["status_code"])


class MarketplaceOttoToggleByKidAPIView(APIView):
    permission_classes = [SessionRolePermission]

    def post(self, request):
        actor = session_actor(request)
        serializer = MarketplaceDeactivateByKidSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data
        result = deactivate_otto_by_kid_number(
            kid_number=str(validated["kid_number"]).strip(),
            kid_id=validated.get("kid_id"),
            inactive=bool(validated.get("inactive", True)),
            actor=actor,
            place=validated.get("place"),
        )
        if 200 <= result["status_code"] < 300:
            _record_marketplace_change(
                request,
                kid_number=str(validated["kid_number"]).strip(),
                kid_id=validated.get("kid_id"),
                inactive=bool(validated.get("inactive", True)),
                channel="OTTO",
            )
        return Response(result["payload"], status=result["status_code"])


class MarketplaceKauflandToggleByKidAPIView(APIView):
    permission_classes = [SessionRolePermission]

    def post(self, request):
        actor = session_actor(request)
        serializer = MarketplaceKauflandToggleByKidSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data
        result = deactivate_kaufland_by_kid_number(
            kid_number=str(validated["kid_number"]).strip(),
            inactive=bool(validated.get("inactive", True)),
            actor=actor,
            place=validated.get("place"),
        )
        return Response(result["payload"], status=result["status_code"])


class MarketplaceKauflandToggleByKidAPIView(APIView):
    permission_classes = [SessionRolePermission]

    def post(self, request):
        actor = session_actor(request)
        serializer = MarketplaceKauflandToggleByKidSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data
        result = deactivate_kaufland_by_kid_number(
            kid_number=str(validated["kid_number"]).strip(),
            inactive=bool(validated.get("inactive", True)),
            actor=actor,
            place=validated.get("place"),
        )
        return Response(result["payload"], status=result["status_code"])


class MarketplaceLocalStatusesByKidAPIView(APIView):
    permission_classes = [SessionRolePermission]

    def post(self, request):
        actor = session_actor(request)
        serializer = MarketplaceDeactivateByKidSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data
        result = toggle_local_marketplace_statuses_by_kid_number(
            kid_number=str(validated["kid_number"]).strip(),
            kid_id=validated.get("kid_id"),
            inactive=bool(validated.get("inactive", True)),
            actor=actor,
        )
        if 200 <= result["status_code"] < 300:
            _record_marketplace_change(
                request,
                kid_number=str(validated["kid_number"]).strip(),
                kid_id=validated.get("kid_id"),
                inactive=bool(validated.get("inactive", True)),
                channel="LOCAL",
            )
        return Response(result["payload"], status=result["status_code"])
