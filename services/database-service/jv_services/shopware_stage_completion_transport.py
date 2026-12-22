"""Fixed Stage association I/O. Call only after a durable phase claim."""
import http.client
import json
import ssl

from .shopware_identity import _valid_id
from .shopware_stage_read import Resource, StageReadError, _STAGE_HOST, _TIMEOUT_SECONDS, _exchange, _project, _search_request


def scoped_request(path, *, method, pilot, bearer, language, payload=None):
    product = f"/api/product/{pilot.product_id}"
    allowed = ((method == "PATCH" and path == product and isinstance(payload, dict)
                and (set(payload) in ({"categories"}, {"media"}, {"coverId"})
                     or {"name", "description"} <= set(payload)
                     <= {"name", "description", "metaTitle", "metaDescription", "keywords"}))
               or (method == "POST" and path in ("/api/main-category", "/api/product-visibility")
                   and isinstance(payload, dict) and payload.get("productId") == pilot.product_id)
               or (method == "GET" and payload is None and any(
                   path.startswith(f"/api/{entity}/") and _valid_id(path.rsplit("/", 1)[1])
                   for entity in ("main-category", "product-media", "product-visibility"))))
    if not allowed or not _valid_id(language):
        raise StageReadError("shopware_completion_operation_not_allowed")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    conn = http.client.HTTPSConnection(_STAGE_HOST, port=443, timeout=_TIMEOUT_SECONDS, context=context)
    try:
        conn.request(method, path, None if payload is None else json.dumps(
            payload, separators=(",", ":"), ensure_ascii=False,
        ).encode(), {
            "Authorization": "Bearer " + bearer, "Accept": "application/json",
            "Content-Type": "application/json", "sw-language-id": language, "sw-skip-trigger-flow": "1",
        })
        with conn.getresponse() as response:
            if response.status not in ((404,) if method == "GET" else (200, 204)):
                raise StageReadError("shopware_association_reference_or_mutation_unverified")
    except (OSError, http.client.HTTPException):
        raise StageReadError("shopware_association_transport_unverified") from None
    finally:
        conn.close()


def read_links(resource, *, pilot, bearer):
    if resource not in (Resource.MAIN_CATEGORY, Resource.PRODUCT_MEDIA, Resource.VISIBILITY):
        raise StageReadError("shopware_completion_read_not_allowed")
    path, body = _search_request(resource, 1, None)
    body["filter"] = [{"type": "equals", "field": "productId", "value": pilot.product_id}]
    result = _exchange("POST", path, body, bearer)
    rows, total = result.get("data"), result.get("total")
    if type(total) is not int or not isinstance(rows, list) or len(rows) != total or total > 25:
        raise StageReadError("shopware_association_readback_incomplete")
    entries = [_project(resource, row) for row in rows]
    if len({row["id"] for row in entries}) != total or any(row.get("productId") != pilot.product_id for row in entries):
        raise StageReadError("shopware_association_readback_scope_mismatch")
    return entries


def verify_channel_aliases(reader, pilot, bearer, approved):
    urls, ids, total = set(), set(), None
    for index in range(1, 5):
        page = reader._search_with_bearer(bearer, Resource.SALES_CHANNEL_DOMAIN, page=index)
        if total is not None and page.total != total:
            raise StageReadError("shopware_completion_channel_aliases_unverified")
        total = page.total
        for row in page.records:
            if row["id"] in ids:
                raise StageReadError("shopware_completion_channel_aliases_unverified")
            ids.add(row["id"])
            if row.get("salesChannelId") == pilot.sales_channel_id:
                url = row.get("url")
                if not isinstance(url, str) or not url or url in urls:
                    raise StageReadError("shopware_completion_channel_aliases_unverified")
                urls.add(url)
        if len(ids) == total:
            break
    if len(ids) != total or urls != set(approved):
        raise StageReadError("shopware_completion_channel_aliases_unverified")
