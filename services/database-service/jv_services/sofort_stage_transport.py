"""Fixed Stage host; one intake POST only, no redirects or implicit retries."""
import http.client
import json
import os
import re
from datetime import datetime
from urllib.parse import urlencode
from .shopware_stage_read import _STAGE_HOST, ShopwareStageReader, StageReadCredentials
from .sofort_intake import encode, parse, require, uid

PATH = "/api/_action/jv-stock-item/intake"


def _request(method, path, body=None):
    credential = StageReadCredentials(os.environ.get("JV_SHOPWARE_STAGE_INTAKE_CLIENT_ID",""),
                                      os.environ.get("JV_SHOPWARE_STAGE_INTAKE_CLIENT_SECRET",""))
    bearer = ShopwareStageReader(credential, enabled=True)._token()
    conn = http.client.HTTPSConnection(_STAGE_HOST, timeout=150)
    try:
        conn.request(method, path, body=encode(body) if body is not None else None, headers={"Authorization":f"Bearer {bearer}",
                     "Content-Type":"application/json", "Accept":"application/json", "User-Agent":"WareHub/1.0"})
        reply = conn.getresponse()
        raw = reply.read(2_097_153)
        require(len(raw) <= 2_097_152, "invalid_intake_reply")
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeError):
            data = None
        status = reply.status if reply.status in (200,400,404,409,401,403,429,503) else 502
        return status, data
    finally:
        conn.close()


def submit(body):
    status, data = _request("POST", PATH, body)
    return status, parse(status, data, body["externalId"])


def _stock_item(data, external=None):
    fields = ("externalId", "productId", "productNumber", "stock", "stockRevision", "active", "updatedAt")
    require(isinstance(data, dict) and all(k in data for k in fields), "invalid_intake_stock_reply")
    key = data["externalId"]
    require(isinstance(key, str) and re.fullmatch(r"WH-KID-[1-9][0-9]{0,18}", key)
            and (external is None or external == key)
            and uid(data["productId"]) and isinstance(data["productNumber"], str)
            and 0 < len(data["productNumber"].strip()) <= 255
            and type(data["stock"]) is int and data["stock"] >= 0
            and type(data["stockRevision"]) is int and data["stockRevision"] >= 0
            and type(data["active"]) is bool, "invalid_intake_stock_reply")
    stamp = data["updatedAt"]
    require(isinstance(stamp, str) and 0 < len(stamp) <= 64 and "T" in stamp, "invalid_intake_stock_timestamp")
    try:
        require(datetime.fromisoformat(stamp).utcoffset() is not None, "invalid_intake_stock_timestamp")
    except (ValueError, OverflowError):
        raise ValueError("invalid_intake_stock_timestamp") from None
    return {k: data[k] for k in fields}


def lookup(kid_pk):
    require(type(kid_pk) is int and 0 < kid_pk <= 2**63-1, "invalid_kid_id")
    external = f"WH-KID-{kid_pk}"
    status, data = _request("GET", f"{PATH}/{external}")
    if status == 404:
        return status, {"externalId": external, "code": "unknown_external_id"}
    if status != 200:
        return status, parse(status, data, external)
    return status, _stock_item(data, external)


def stock_page(*, cursor=None, limit=500):
    """One bounded, read-only page; do not advance the caller's cursor on error."""
    require(os.getenv("APP_ENV") == "stage", "stock_pages_stage_only")
    require(type(limit) is int and 1 <= limit <= 500, "invalid_stock_page_limit")
    require(cursor is None or isinstance(cursor, str) and 0 < len(cursor) <= 4096
            and all(c.isprintable() for c in cursor), "invalid_stock_cursor")
    query = {"limit": limit}
    if cursor is not None:
        query["cursor"] = cursor
    status, data = _request("GET", f"{PATH}?{urlencode(query)}")
    if status != 200:
        return status, {"code": "stock_page_unavailable"}
    require(isinstance(data, dict) and isinstance(data.get("items"), list) and len(data["items"]) <= limit
            and type(data.get("hasMore")) is bool and "nextCursor" in data, "invalid_stock_page")
    next_cursor = data["nextCursor"]
    require(isinstance(next_cursor, str) and 0 < len(next_cursor) <= 4096
            and all(c.isprintable() for c in next_cursor)
            and (not data["hasMore"] or next_cursor != cursor), "invalid_next_stock_cursor")
    items = [_stock_item(item) for item in data["items"]]
    require(len({item["externalId"] for item in items}) == len(items), "duplicate_stock_page_identity")
    return status, {"items": items, "nextCursor": next_cursor, "hasMore": data["hasMore"]}
