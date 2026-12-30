"""SPEC-080: one external stock instance, never a direct Shopware product write."""
import hashlib
import ipaddress
import json
import re
from decimal import Decimal
from urllib.parse import urlsplit

ID = re.compile(r"[a-fA-F0-9]{32}")
LIMIT = 1024 * 1024


def require(test, field):
    if not test:
        raise ValueError(field)


def uid(value):
    return isinstance(value, str) and bool(ID.fullmatch(value))


def image(value):
    require(isinstance(value, str) and not any(c.isspace() for c in value), "images")
    parts = urlsplit(value)
    host = (parts.hostname or "").lower()
    require(parts.scheme == "https" and "." in host and not host.endswith((".local", ".localhost", ".internal"))
            and not parts.username and not parts.password and parts.port in (443, None), "images")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return value
    raise ValueError("images")


def money(value, zero=False):
    require(isinstance(value, (str, Decimal, int, float)) and type(value) is not bool, "price")
    require(re.fullmatch(r"\d{1,13}(?:\.\d{1,2})?", str(value)), "price")
    amount = Decimal(str(value))
    require(amount >= 0 if zero else amount > 0, "price")
    return float(amount)


def encode(body):
    raw = json.dumps(body, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    require(len(raw) <= LIMIT, "payload_too_large")
    return raw


def fingerprint(body):
    return hashlib.sha256(encode(body)).hexdigest()


def build(row, draft):
    require(row["account"] == "JV" and not any(row[k] for k in ("archived", "in_transit", "b_ware"))
            and row["stock_status"] == "in_stock", "ineligible_kid")
    required = {"name", "categoryId"}
    optional = {"description", "attributes", "shippingPrice", "deliveryTime", "decision"}
    require(isinstance(draft, dict) and required <= draft.keys() <= required | optional, "draft_fields")
    name = draft["name"]
    require(isinstance(name, str) and 0 < len(name.strip()) <= 255 and uid(draft["categoryId"]), "name_or_category")
    ean, stock = row["ean__main_ean_jv"], row["product_attributes__quantity"]
    require(isinstance(ean, str) and re.fullmatch(r"[0-9]{8,14}", ean), "original_ean")
    require(type(stock) is int and stock >= 1 and row["product_attributes__currency"] == "EUR", "stock_or_currency")
    photos = row["photo"]
    require(isinstance(photos, list) and 1 <= len(photos) <= 20, "images")
    body = {**draft, "externalId": f"WH-KID-{row['pk']}", "ean": ean, "stock": stock, "name": name.strip(),
            "price": money(row["product_attributes__price"]), "images": [image(x) for x in photos]}
    if "description" in body:
        require(isinstance(body["description"], str), "description")
    if "shippingPrice" in body:
        body["shippingPrice"] = money(body["shippingPrice"], zero=True)
    if "deliveryTime" in body:
        t = body["deliveryTime"]
        require(isinstance(t, dict) and set(t) == {"min", "max", "unit"} and type(t["min"]) is int
                and type(t["max"]) is int and 0 <= t["min"] <= t["max"] and t["unit"] in ("day","week","month"), "deliveryTime")
    attrs = body.get("attributes", [])
    require(isinstance(attrs, list), "attributes")
    seen = set()
    for a in attrs:
        require(isinstance(a, dict) and set(a) == {"propertyGroupId","values"} and uid(a["propertyGroupId"])
                and a["propertyGroupId"].lower() not in seen and isinstance(a["values"], list) and a["values"]
                and all(isinstance(v, str) and v.strip() for v in a["values"]), "attributes")
        seen.add(a["propertyGroupId"].lower())
    if "decision" in body:
        d = body["decision"]
        require(isinstance(d, dict) and ((set(d) == {"createNew"} and d["createNew"] is True) or
                (set(d) in ({"productId"}, {"productId","optionSelections"}) and uid(d["productId"])
                 and isinstance(d.get("optionSelections", {}), dict) and
                 all(uid(k) and uid(v) for k,v in d.get("optionSelections", {}).items()))), "decision")
    encode(body)
    return body


def stock_change(row, revision):
    """A stock PATCH is not supported; send only these fields to the same intake."""
    require(row["account"] == "JV" and not any(row[k] for k in ("archived","in_transit","b_ware")), "ineligible_kid")
    require(row["stock_status"] in ("out","in_stock"), "stock_status")
    quantity = 0 if row["stock_status"] == "out" else row["product_attributes__quantity"]
    require(type(quantity) is int and quantity >= 0, "stock")
    require(revision is None or type(revision) is int and revision >= 0, "stockRevision")
    require(quantity == 0 or revision is not None, "stockRevision")
    payload = {"externalId": f"WH-KID-{row['pk']}", "stock":quantity}
    if revision is not None:
        payload["stockRevision"] = revision
    return payload


def parse(status, data, expected):
    if status == 200:
        fields = ("result","externalId","originalProductId","productId","productNumber","stock","stockRevision","active")
        require(isinstance(data, dict) and all(k in data for k in fields)
                and data["externalId"] == expected and uid(data["productId"]) and uid(data["originalProductId"])
                and data["result"] in ("created_new","created_on_existing","updated")
                and isinstance(data["productNumber"], str) and data["productNumber"].strip()
                and type(data["stock"]) is int and data["stock"] >= 0
                and type(data["stockRevision"]) is int and data["stockRevision"] >= 0
                and type(data["active"]) is bool, "invalid_intake_receipt")
        return {k: data[k] for k in fields}
    if status in (400,409) and isinstance(data, dict) and isinstance(data.get("errors"), list):
        errors = []
        for e in data["errors"]:
            if not isinstance(e, dict) or not str(e.get("code", "")).startswith("JV_STOCK_ITEM__"):
                continue
            error = {k:e[k] for k in ("code","detail","source","meta") if k in e}
            meta = error.get("meta")
            params = meta.get("parameters") if isinstance(meta, dict) else None
            candidates = params.get("candidates") if isinstance(params, dict) else None
            if isinstance(candidates, list):
                safe = []
                for candidate in candidates:
                    if not isinstance(candidate, dict) or not uid(candidate.get("productId")):
                        continue
                    projected = {k:candidate[k] for k in ("productId","name","productNumber","attributes","optionGroups") if k in candidate}
                    try:
                        projected["imageUrl"] = image(candidate.get("imageUrl"))
                    except (TypeError,ValueError):
                        projected["imageUrl"] = None
                    safe.append(projected)
                error["meta"] = {**meta, "parameters":{**params, "candidates":safe}}
            errors.append(error)
        if errors:
            return {"externalId":expected, "errors":errors}
    return {"externalId":expected, "code": {
        401:"intake_credentials_refused",403:"intake_permission_denied",429:"intake_rate_limited",
        503:"intake_unavailable"}.get(status,"intake_outcome_unknown")}
