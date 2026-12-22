from __future__ import annotations

from .models import ImportedProduct
from .views_read import (
    JVDeliveryOptionsAPIView as _BaseJVDeliveryOptionsAPIView,
    JVRubricsTreeAPIView as _BaseJVRubricsTreeAPIView,
    JVLocalProductByEANAPIView as _BaseJVLocalProductByEANAPIView,
    JVProductByEANAPIView as _BaseJVProductByEANAPIView,
    JVSitesByEANAPIView as _BaseJVSitesByEANAPIView,
)
from .views_batch import (
    JVBatchApplyByEANAPIView as _BaseJVBatchApplyByEANAPIView,
    JVBatchJobStatusAPIView as _BaseJVBatchJobStatusAPIView,
    JVBatchPlanByEANAPIView as _BaseJVBatchPlanByEANAPIView,
    JVProductCreateJobEnqueueAPIView as _BaseJVProductCreateJobEnqueueAPIView,
)
from .views_write import (
    JVProductCreateAndPushAPIView as _BaseJVProductCreateAndPushAPIView,
    JVProductCreateByEANAPIView as _BaseJVProductCreateByEANAPIView,
    JVProductUpdateByEANAPIView as _BaseJVProductUpdateByEANAPIView,
)
class _ForcedSiteMixin:
    forced_site: str = ""

    def dispatch(self, request, *args, **kwargs):
        # Force JV site family by namespace.
        if self.forced_site:
            query = request.GET.copy()
            query["site"] = self.forced_site
            request.GET = query
        return super().dispatch(request, *args, **kwargs)

class JVProductByEANAPIView(_ForcedSiteMixin, _BaseJVProductByEANAPIView):
    forced_site = ImportedProduct.Site.JV


class JVProductByArtikelnrAPIView(JVProductByEANAPIView):
    pass


class JVSitesByEANAPIView(_ForcedSiteMixin, _BaseJVSitesByEANAPIView):
    forced_site = ImportedProduct.Site.JV


class JVSitesByArtikelnrAPIView(JVSitesByEANAPIView):
    pass


class JVRubricsTreeAPIView(_ForcedSiteMixin, _BaseJVRubricsTreeAPIView):
    forced_site = ImportedProduct.Site.JV

class JVDeliveryOptionsAPIView(_ForcedSiteMixin, _BaseJVDeliveryOptionsAPIView):
    forced_site = ImportedProduct.Site.JV

class JVProductCreateAndPushAPIView(_ForcedSiteMixin, _BaseJVProductCreateAndPushAPIView):
    forced_site = ImportedProduct.Site.JV

    def get(self, request):
        if request.query_params.get("shopware_new_site_preview") == "1":
            from .shopware_stage_new_site_view import preview_new_site

            return preview_new_site(request)
        if request.query_params.get("shopware_preview") != "1":
            from rest_framework.response import Response
            return Response({"code": "shopware_preview_not_requested"}, status=405)
        from .shopware_stage_workbench import preview_shopware_workbench

        return preview_shopware_workbench(request)

    def post(self, request, *args, **kwargs):
        if isinstance(request.data, dict) and ({"shopware_new_site_create", "shopware_new_site_reconcile"} & request.data.keys()):
            from .shopware_stage_new_site_view import apply_new_site_create

            return apply_new_site_create(request)
        if isinstance(request.data, dict) and (
            any(marker in request.data for marker in ("shopware_inactive_create", "shopware_complete_step", "shopware_reconcile_scalar"))
        ):
            from .shopware_stage_create_view import apply_pinned_shopware_create

            return apply_pinned_shopware_create(request)
        return super().post(request, *args, **kwargs)

class JVLocalProductByEANAPIView(_ForcedSiteMixin, _BaseJVLocalProductByEANAPIView):
    forced_site = ImportedProduct.Site.JV


class JVLocalProductByArtikelnrAPIView(JVLocalProductByEANAPIView):
    pass


class JVProductUpdateByEANAPIView(_ForcedSiteMixin, _BaseJVProductUpdateByEANAPIView):
    forced_site = ImportedProduct.Site.JV


class JVProductUpdateByArtikelnrAPIView(JVProductUpdateByEANAPIView):
    def patch(self, request, ean: str):
        if "shopware_localized" in request.data:
            from .shopware_stage_localized_view import apply_shopware_localized_pilot

            return apply_shopware_localized_pilot(request, ean)
        return super().patch(request, ean)


class JVProductSyncByEANAPIView(_ForcedSiteMixin, _BaseJVProductCreateByEANAPIView):
    forced_site = ImportedProduct.Site.JV


class JVProductSyncByArtikelnrAPIView(JVProductSyncByEANAPIView):
    pass


class JVBatchApplyByEANAPIView(_ForcedSiteMixin, _BaseJVBatchApplyByEANAPIView):
    forced_site = ImportedProduct.Site.JV


class JVBatchApplyByArtikelnrAPIView(JVBatchApplyByEANAPIView):
    pass


class JVBatchPlanByEANAPIView(_ForcedSiteMixin, _BaseJVBatchPlanByEANAPIView):
    forced_site = ImportedProduct.Site.JV


class JVBatchPlanByArtikelnrAPIView(JVBatchPlanByEANAPIView):
    pass


class JVBatchJobStatusAPIView(_ForcedSiteMixin, _BaseJVBatchJobStatusAPIView):
    forced_site = ImportedProduct.Site.JV

class JVProductCreateJobEnqueueAPIView(_ForcedSiteMixin, _BaseJVProductCreateJobEnqueueAPIView):
    forced_site = ImportedProduct.Site.JV
