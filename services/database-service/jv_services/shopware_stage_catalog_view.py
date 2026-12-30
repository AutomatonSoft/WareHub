"""Authenticated, read-only preview; old Cosmoshop and Sofort write routes untouched."""
import os

from rest_framework.response import Response
from rest_framework.views import APIView
from database.permissions import SessionRolePermission

from .shopware_identity import _valid_id
from .shopware_stage_localized_view import _credentials
from .shopware_stage_read import StageReadError
from .shopware_catalog_cache import CatalogCache, CachedCatalogReader
from redis import Redis
from .shopware_stage_catalog import DOMAINS, attributes, binding, children, options


class ShopwareStageCatalogAPIView(APIView):
    permission_classes = [SessionRolePermission]

    def get(self, request):
        headers = {"Cache-Control": "no-store"}
        if os.getenv("APP_ENV") != "stage":
            return Response({"code": "shopware_stage_only"}, status=404, headers=headers)
        q = request.query_params
        site, kind = q.get("site_key"), q.get("kind", "children")
        parent, cat, attr = q.get("parent_id"), q.get("category_id"), q.get("attribute_id")
        try:
            page = int(q.get("page", "1"))
        except ValueError:
            page = 0
        if (site not in DOMAINS or kind not in {"children", "attributes", "options"} or not 1 <= page <= 200
                or (kind == "children" and parent is not None and not _valid_id(parent))
                or (kind != "children" and not _valid_id(cat))
                or (kind == "options" and not _valid_id(attr))):
            return Response({"code": "shopware_catalog_invalid"}, status=400, headers=headers)
        redis_url = os.getenv("JV_SOURCE_DB_REDIS_URL", "").strip()
        if not redis_url:
            return Response({"code": "shopware_catalog_cache_unavailable"}, status=503, headers=headers)
        redis = None
        try:
            credentials = _credentials("JV_SHOPWARE_STAGE_READ")
            redis = Redis.from_url(redis_url, socket_connect_timeout=3, socket_timeout=3)
            reader = CachedCatalogReader(credentials, CatalogCache(redis, credentials.client_id))
            token = reader._token()
            bound = binding(reader, token, site)
            if kind == "children":
                result = children(reader, token, bound, parent, page)
            elif kind == "attributes":
                result = attributes(reader, token, bound, cat, page)
            else:
                result = options(reader, token, bound, cat, attr, page)
        except StageReadError as error:
            return Response({"code": str(error), "provider": "shopware-stage"}, status=503, headers=headers)
        finally:
            if redis is not None:
                redis.close()
        return Response({"provider": "shopware-stage", "site_key": site, **result}, headers=headers)
