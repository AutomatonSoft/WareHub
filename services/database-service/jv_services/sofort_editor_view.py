"""Stage-only Product Editor. The remote lookup proves an existing externalId."""
import hmac
import http.client
import os
from rest_framework.response import Response
from database.ftp_upload import normalize_managed_public_photo_value
from database.models import Kid
from . import sofort_stage_transport as transport
from .shopware_stage_pilot_auth import stage_admin_with_csrf
from .shopware_stage_read import StageReadError
from .sofort_editor import edit_body, edit_digest
from .sofort_stage_view import SofortStageAPIView, _submit_enabled


class SofortEditorView(SofortStageAPIView):
    def post(self, request, pk):
        if os.getenv("APP_ENV") != "stage":
            return Response({"code":"stage_only"}, status=404)
        if not stage_admin_with_csrf(request):
            return Response({"code":"stage_admin_csrf_required"}, status=403)
        data = request.data
        if not isinstance(data,dict) or data.get("action") not in ("preview","apply"):
            return Response({"code":"invalid_editor_action"},status=400)
        apply = data["action"] == "apply"
        if set(data) != ({"action","edits","ean","fingerprint"} if apply else {"action","edits","ean"}):
            return Response({"code":"invalid_editor_fields"},status=400)
        if apply and not _submit_enabled(pk):
            return Response({"code":"intake_submission_disabled"},status=503)
        row = Kid.objects.filter(pk=pk,account="JV").values("pk","account","archived","photo","ean__main_ean_jv").first()
        if not row:
            return Response({"code":"unknown_jv_kid"},status=404)
        try:
            row["photo"] = normalize_managed_public_photo_value(row["photo"])
            body = edit_body(row,data["ean"],data["edits"])
        except (TypeError,ValueError,ArithmeticError) as exc:
            return Response({"code":"invalid_edit","field":str(exc)[:100]},status=422)
        try:
            status, linked = transport.lookup(pk)
            if status != 200:
                return Response(linked,status=status)
            digest = edit_digest(body,linked)
            if not apply:
                return Response({"payload":body,"productNumber":linked["productNumber"],"fingerprint":digest})
            if not isinstance(data["fingerprint"],str) or not hmac.compare_digest(digest.encode(),data["fingerprint"].encode()):
                return Response({"code":"preview_changed"},status=409)
            status, receipt = transport.submit(body)
            if status == 200 and (receipt["result"] != "updated" or receipt["productId"] != linked["productId"]
                                  or receipt["productNumber"] != linked["productNumber"]):
                return Response({"code":"update_outcome_unconfirmed"},status=502)
            return Response(receipt,status=status)
        except (ValueError,StageReadError,OSError,http.client.HTTPException):
            return Response({"code":"update_outcome_unconfirmed" if apply else "intake_lookup_unavailable"},status=502)
