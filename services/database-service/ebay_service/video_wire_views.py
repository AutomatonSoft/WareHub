"""Private relay route; default OFF even if reachable by an ordinary session."""
import os

from django.core.exceptions import DisallowedHost
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from .video_wire import authorized, execute_wire, EbayHold

class VGenEbaySenderPermission(BasePermission):
    def has_permission(self, request, view):
        try:
            host=request.get_host()
        except DisallowedHost:
            return False
        return authorized(supplied=request.headers.get("X-VGen-Ebay-Sender",""),host=host,
                          enabled=os.environ.get("VGEN_EBAY_RELAY_ENABLED","false"),
                          expected=os.environ.get("VGEN_EBAY_RELAY_TOKEN",""),
                          allowed_host=os.environ.get("VGEN_EBAY_RELAY_HOST",""))

class VGenEbayVideoAPIView(APIView):
    permission_classes=[VGenEbaySenderPermission]
    authentication_classes=[]
    parser_classes=[]
    http_method_names=["post"]
    def post(self, request):
        # Never parse request.data or request.body: raw input is bounded in execute_wire.
        try:
            result=execute_wire(request.headers.get("X-VGen-Ebay-Meta",""),request.stream,
                                request.META.get("CONTENT_LENGTH",""))
        except EbayHold:
            # Sender cannot treat failure as safely retryable; never expose credentials.
            result={"code":"EBAY_PHASE_UNCONFIRMED"}
            response=Response(result,status=409)
        except Exception:
            # OAuth/client transport errors may include sensitive details.
            response=Response({"code":"EBAY_PHASE_UNCONFIRMED"},status=502)
        else:
            response=Response(result)
        response["Cache-Control"]="no-store"
        return response
