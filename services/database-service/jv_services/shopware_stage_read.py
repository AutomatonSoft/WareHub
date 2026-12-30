"""Narrow, unconfigured-by-default Shopware Stage catalog reader."""

import http.client
import json
import re
import ssl
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from urllib.parse import urlencode

from .shopware_identity import _valid_id


_STAGE_HOST = "stage.jvmeubles.be"
_PAGE_SIZE = 25
_MAX_PAGE = 20
_TIMEOUT_SECONDS = 8
_MAX_RESPONSE = 1_000_000
_BEARER = re.compile(r"[A-Za-z0-9._~+/-]{1,8192}={0,2}")


class Resource(str, Enum):
    PRODUCT = "product"
    CATEGORY = "category"
    CATEGORY_ATTRIBUTE = "jv-catalog-category-attribute"
    PROPERTY_GROUP = "property-group"
    PROPERTY_OPTION = "property-group-option"
    MAIN_CATEGORY = "main-category"
    SALES_CHANNEL = "sales-channel"
    SALES_CHANNEL_DOMAIN = "sales-channel-domain"
    LANGUAGE = "language"
    LOCALE = "locale"
    UNIT = "unit"
    TAX = "tax"
    CURRENCY = "currency"
    MANUFACTURER = "product-manufacturer"
    DELIVERY_TIME = "delivery-time"
    MEDIA = "media"
    MEDIA_FOLDER = "media-folder"
    PRODUCT_MEDIA = "product-media"
    VISIBILITY = "product-visibility"


_FIELDS = MappingProxyType({
    Resource.PRODUCT: ("id", "productNumber", "ean", "active", "parentId", "taxId", "manufacturerId",
                       "deliveryTimeId", "coverId", "categoryIds", "childCount", "name", "description",
                       "stock", "manufacturerNumber", "metaTitle", "metaDescription", "keywords"),
    Resource.CATEGORY: ("id", "parentId", "name", "active", "visible", "level", "path", "childCount", "type", "translated"),
    Resource.CATEGORY_ATTRIBUTE: ("id", "categoryId", "categoryGroupId", "attributeId", "attributeName",
                                  "attributeType", "featureRelevance", "multiValue", "active", "enabled",
                                  "storage", "propertyGroupId", "customFieldName"),
    Resource.PROPERTY_GROUP: ("id", "name", "translated"),
    Resource.PROPERTY_OPTION: ("id", "groupId", "name", "position", "translated"),
    Resource.MAIN_CATEGORY: ("id", "salesChannelId", "productId", "categoryId"),
    Resource.SALES_CHANNEL: ("id", "name", "active", "languageId", "currencyId", "navigationCategoryId"),
    Resource.SALES_CHANNEL_DOMAIN: ("id", "url", "salesChannelId", "languageId", "currencyId"),
    Resource.LANGUAGE: ("id", "name", "localeId", "parentId"),
    Resource.LOCALE: ("id", "code", "name", "territory"),
    Resource.UNIT: ("id", "name", "shortCode"),
    Resource.TAX: ("id", "name", "taxRate"),
    Resource.CURRENCY: ("id", "isoCode", "factor", "name"),
    Resource.MANUFACTURER: ("id", "name"),
    Resource.DELIVERY_TIME: ("id", "name", "min", "max", "unit"),
    Resource.MEDIA: ("id", "fileName", "fileExtension", "mimeType", "hasFile", "mediaFolderId"),
    Resource.MEDIA_FOLDER: ("id", "parentId", "name"),
    Resource.PRODUCT_MEDIA: ("id", "productId", "mediaId", "position"),
    Resource.VISIBILITY: ("id", "productId", "salesChannelId", "visibility"),
})


class StageReadError(RuntimeError):
    """A bounded, non-secret failure code; never includes headers or bodies."""


@dataclass(frozen=True)
class StageReadCredentials:
    client_id: str = field(repr=False)
    client_secret: str = field(repr=False)


def _resource(value: Resource) -> Resource:
    if type(value) is not Resource:
        raise StageReadError("resource_not_allowed")
    return value


def _search_request(resource: Resource, page: int, product_number: str | None) -> tuple[str, dict]:
    resource = _resource(resource)
    if type(page) is not int or not 1 <= page <= _MAX_PAGE:
        raise StageReadError("page_out_of_bounds")
    if resource is Resource.PRODUCT:
        if (
            not isinstance(product_number, str) or not product_number
            or len(product_number) > 64 or product_number.strip() != product_number
            or not product_number.isprintable()
        ):
            raise StageReadError("exact_product_number_required")
    elif product_number is not None:
        raise StageReadError("product_filter_not_allowed")
    body = {
        "page": page,
        "limit": _PAGE_SIZE,
        "total-count-mode": 1,
        "sort": [{"field": "id", "order": "ASC"}],
        "includes": {resource.value.replace("-", "_"): list(_FIELDS[resource])},
    }
    if product_number is not None:
        body["filter"] = [{"type": "equals", "field": "productNumber", "value": product_number}]
    return f"/api/search/{resource.value}", body


def _detail_path(resource: Resource, item_id: str) -> str:
    resource = _resource(resource)
    if not _valid_id(item_id):
        raise StageReadError("invalid_identifier")
    entity = resource.value.replace("-", "_")
    projection = urlencode([(f"includes[{entity}][]", name) for name in _FIELDS[resource]])
    return f"/api/{resource.value}/{item_id}?{projection}"


@dataclass(frozen=True)
class SearchPage:
    records: tuple[dict, ...]
    page: int
    total: int


class ShopwareStageReader:
    """Fixed connection destination and operation set. Do not inject runtime URLs."""

    def __init__(self, credentials: StageReadCredentials | None = None, *, enabled: bool = False):
        self._credentials = credentials if enabled is True else None

    def search(
        self, resource: Resource, *, page: int = 1, product_number: str | None = None,
    ) -> SearchPage:
        _search_request(resource, page, product_number)
        return self._search_with_bearer(self._token(), resource, page=page, product_number=product_number)

    def _search_with_bearer(self, bearer: str, resource: Resource, *, page: int = 1,
                            product_number: str | None = None) -> SearchPage:
        path, body = _search_request(resource, page, product_number)
        response = _exchange("POST", path, body, bearer)
        records = response.get("data")
        total = response.get("total")
        if (
            not isinstance(records, list) or len(records) > _PAGE_SIZE
            or type(total) is not int or total < 0
            or len(records) != min(_PAGE_SIZE, max(0, total - (page - 1) * _PAGE_SIZE))
        ):
            raise StageReadError("invalid_catalog_page")
        projected = tuple(_project(resource, row) for row in records)
        if resource is Resource.PRODUCT and any(row.get("productNumber") != product_number for row in projected):
            raise StageReadError("catalog_identity_mismatch")
        if len({row["id"] for row in projected}) != len(projected):
            raise StageReadError("catalog_identity_mismatch")
        return SearchPage(projected, page, total)

    def detail(self, resource: Resource, item_id: str) -> dict:
        _detail_path(resource, item_id)
        return self._detail_with_bearer(self._token(), resource, item_id)

    def _detail_with_bearer(self, bearer: str, resource: Resource, item_id: str, *, language_id: str | None = None) -> dict:
        path = _detail_path(resource, item_id)
        response = (_exchange("GET", path, None, bearer, language_id=language_id)
                    if language_id is not None else _exchange("GET", path, None, bearer))
        row = _project(resource, response.get("data", response))
        if row["id"] != item_id:
            raise StageReadError("catalog_identity_mismatch")
        return row

    def _token(self) -> str:
        credentials = self._credentials
        if not isinstance(credentials, StageReadCredentials) or any(
            not isinstance(value, str) or not value or value.strip() != value or len(value) > 512
            for value in (credentials.client_id, credentials.client_secret)
        ):
            raise StageReadError("stage_read_not_configured")
        response = _exchange("POST", "/api/oauth/token", {
            "grant_type": "client_credentials",
            "client_id": credentials.client_id,
            "client_secret": credentials.client_secret,
        }, None)
        token = response.get("access_token")
        if (
            not isinstance(token, str) or _BEARER.fullmatch(token) is None
            or str(response.get("token_type", "")).lower() != "bearer"
        ):
            raise StageReadError("invalid_auth_reply")
        return token


def _project(resource: Resource, row: object) -> dict:
    if not isinstance(row, dict) or not _valid_id(row.get("id")):
        raise StageReadError("invalid_catalog_record")
    projected = {}
    for name in _FIELDS[resource]:
        if name not in row:
            continue
        value = row[name]
        if name == "categoryIds" and isinstance(value, list) and all(_valid_id(item) for item in value):
            projected[name] = value
        elif name == "translated" and resource in {Resource.CATEGORY, Resource.PROPERTY_GROUP, Resource.PROPERTY_OPTION} and isinstance(value, dict):
            translated_name = value.get("name")
            if translated_name is not None and not isinstance(translated_name, str):
                raise StageReadError("invalid_catalog_record")
            projected[name] = {"name": translated_name}
        elif value is None or type(value) in {str, int, bool, float}:
            projected[name] = value
        else:
            raise StageReadError("invalid_catalog_record")
    return projected


def _allowed_request(method: str, path: str, *, has_body: bool, authenticated: bool) -> bool:
    if not authenticated:
        return method == "POST" and path == "/api/oauth/token" and has_body
    for resource in Resource:
        if method == "POST" and has_body and path == f"/api/search/{resource.value}":
            return True
        prefix = f"/api/{resource.value}/"
        if method == "GET" and not has_body and path.startswith(prefix):
            item_id = path[len(prefix):].split("?", 1)[0]
            return _valid_id(item_id) and path == _detail_path(resource, item_id)
    return False


def _http_error(status: int, *, authenticated: bool) -> StageReadError:
    if status in {401, 403}:
        phase = "catalog_read" if authenticated else "oauth"
        return StageReadError(f"{phase}_http_{status}")
    return StageReadError({404: "not_found", 429: "rate_limited"}.get(status, "unexpected_http_status"))


def _exchange(method: str, path: str, body: dict | None, bearer: str | None, *, language_id: str | None = None) -> dict:
    if not _allowed_request(method, path, has_body=body is not None, authenticated=bearer is not None):
        raise StageReadError("request_not_allowed")
    localized_search = method == "POST" and path in {
        "/api/search/category", "/api/search/jv-catalog-category-attribute", "/api/search/property-group", "/api/search/property-group-option",
    }
    if language_id is not None and (bearer is None or (method != "GET" and not localized_search) or not _valid_id(language_id)):
        raise StageReadError("read_language_context_invalid")
    # Direct HTTPSConnection has no proxy or redirect machinery. Do not enable
    # debug logging or SSL key logging; require the OS trusted CA certificate set.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    conn = http.client.HTTPSConnection(_STAGE_HOST, port=443, timeout=_TIMEOUT_SECONDS, context=context)
    try:
        headers = {"Accept": "application/json", "User-Agent": "WareHub/1.0"}
        if bearer is not None:
            headers["Authorization"] = "Bearer " + bearer
        if language_id is not None:
            headers["sw-language-id"] = language_id
        payload = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            payload = json.dumps(body, separators=(",", ":")).encode()
        conn.request(method, path, body=payload, headers=headers)
        with conn.getresponse() as response:
            if response.status != 200:
                raise _http_error(response.status, authenticated=bearer is not None)
            if response.getheader("Content-Type", "").split(";", 1)[0].lower().strip() != "application/json":
                raise StageReadError("unexpected_content_type")
            raw = response.read(_MAX_RESPONSE + 1)
            if len(raw) > _MAX_RESPONSE:
                raise StageReadError("response_too_large")
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise StageReadError("invalid_reply")
        return result
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        raise StageReadError("stage_read_unavailable") from None
    finally:
        conn.close()
