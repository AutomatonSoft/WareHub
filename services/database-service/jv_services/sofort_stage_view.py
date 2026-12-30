"""Explicitly preview/submit one JV KID to the Shopware Stage intake plugin."""
import hmac
import http.client
import os
from datetime import UTC, datetime
from django.middleware.csrf import get_token
from rest_framework.response import Response
from rest_framework.views import APIView

from database.ftp_upload import normalize_managed_public_photo_value
from database.models import IdempotencyRecord, Kid
from database.permissions import SessionRolePermission
from . import sofort_stage_transport as transport
from .shopware_stage_pilot_auth import stage_admin_with_csrf
from .shopware_stage_read import StageReadError
from .shopware_stage_workbench import _admin_read
from .sofort_intake import build, fingerprint, stock_change

SCOPE = "shopware.stage.jv.sofort.intake"
FIELDS = ("pk","account","archived","in_transit","b_ware","stock_status","photo","ean__main_ean_jv",
          "product_attributes__quantity","product_attributes__price","product_attributes__currency")


def _submit_enabled(pk):
    return (os.getenv("JV_SHOPWARE_STAGE_INTAKE_ENABLED") == "true"
            and os.getenv("JV_SHOPWARE_STAGE_INTAKE_KID_ID") == str(pk)
            and bool(os.getenv("JV_SHOPWARE_STAGE_INTAKE_CLIENT_ID"))
            and bool(os.getenv("JV_SHOPWARE_STAGE_INTAKE_CLIENT_SECRET")))


class SofortStageAPIView(APIView):
    permission_classes = [SessionRolePermission]

    def get(self, request, pk):
        if os.getenv("APP_ENV") != "stage":
            return Response({"code":"stage_only"}, status=404)
        if not _admin_read(request):
            return Response({"code":"stage_admin_required"}, status=403)
        return Response({"csrf_token":get_token(request._request),
                         "submitEnabled":_submit_enabled(pk)},
                        headers={"Cache-Control":"no-store"})

    def post(self, request, pk):
        if os.getenv("APP_ENV") != "stage":
            return Response({"code":"stage_only"}, status=404)
        if not stage_admin_with_csrf(request):
            return Response({"code":"stage_admin_csrf_required"}, status=403)
        data = request.data
        action = data.get("action") if isinstance(data, dict) else None
        formats = {"lookup":{"action"}, "preview":{"action","draft"}, "submit":{"action","draft","fingerprint"}}
        formats.update({"preview_stock":{"action","stockRevision"}, "submit_stock":{"action","stockRevision","fingerprint"}})
        if not isinstance(action,str) or action not in formats or set(data) != formats[action]:
            return Response({"code":"invalid_action_fields"}, status=400)
        row = Kid.objects.filter(pk=pk, account="JV").values(*FIELDS).first()
        if not row:
            return Response({"code":"unknown_jv_kid"},status=404)
        if action == "lookup":
            try:
                status, result = transport.lookup(pk)
            except (ValueError, StageReadError, OSError, http.client.HTTPException):
                return Response({"code":"intake_lookup_unavailable"},status=502)
            return Response(result,status=status)
        row["photo"] = normalize_managed_public_photo_value(row["photo"])
        try:
            body = stock_change(row,data["stockRevision"]) if action.endswith("_stock") else build(row,data["draft"])
            digest = fingerprint(body)
        except (TypeError,ValueError,ArithmeticError) as exc:
            return Response({"code":"invalid_intake_fields","field":str(exc)[:100]},status=422)
        if action.startswith("preview"):
            return Response({"payload":body,"fingerprint":digest})
        if not _submit_enabled(pk):
            return Response({"code":"intake_submission_disabled"},status=503)
        if not isinstance(data["fingerprint"], str) or not hmac.compare_digest(digest.encode(),data["fingerprint"].encode()):
            return Response({"code":"preview_changed"},status=409)
        key = body["externalId"]
        # Repeated identical confirmations are satisfied locally. Shopware also serializes
        # concurrent/retried receipts by externalId; never infer a new instance on conflict.
        cached = IdempotencyRecord.objects.filter(scope=SCOPE, idem_key=key, request_hash=digest, state="completed").first()
        if cached and action == "submit":
            return Response({**cached.response_payload, "cached":True})
        if "decision" in body:
            base = fingerprint({k:v for k,v in body.items() if k != "decision"})
            prior = IdempotencyRecord.objects.filter(scope=SCOPE+".choice", idem_key=key, request_hash=base).first()
            if not prior:
                return Response({"code":"choice_requires_previous_conflict"},status=409)
        try:
            status, result = transport.submit(body)
        except (ValueError, StageReadError, OSError, http.client.HTTPException):
            return Response({"code":"intake_outcome_unconfirmed","externalId":key},status=502)
        if status == 200 or (status == 409 and any(err["code"] in
                ("JV_STOCK_ITEM__CHOICE_REQUIRED","JV_STOCK_ITEM__INVALID_DECISION") for err in result.get("errors",[]))):
            success = status == 200
            IdempotencyRecord.objects.update_or_create(scope=SCOPE if success else SCOPE+".choice", idem_key=key,
                defaults={"request_hash":digest if success else fingerprint({k:v for k,v in body.items() if k != "decision"}),
                          "state":"completed" if success else "choice", "response_payload":result,
                          "status_code":status,"expires_at":datetime(9999,1,1,tzinfo=UTC)})
        return Response(result,status=status)
