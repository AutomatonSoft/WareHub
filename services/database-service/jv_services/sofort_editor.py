"""Update common fields of an existing Sofort only (SPEC-080)."""
from urllib.parse import urlsplit
from .sofort_intake import encode, fingerprint, image, money, require


def edit_body(row, ean, edits):
    require(row["account"] == "JV" and not row["archived"], "ineligible_kid")
    require(isinstance(ean, str) and ean and ean == row["ean__main_ean_jv"], "kid_ean_mismatch")
    require(isinstance(edits, dict) and bool(edits) and edits.keys() <= {
        "price", "shippingPrice", "deliveryTime", "useKidImages"}, "edit_fields")
    body = {"externalId": f"WH-KID-{row['pk']}"}
    for key in ("price", "shippingPrice"):
        if key in edits:
            body[key] = money(edits[key], zero=key == "shippingPrice")
            require(body[key] <= 1000000, key)
    if "deliveryTime" in edits:
        t = edits["deliveryTime"]
        require(isinstance(t, dict) and set(t) == {"min","max","unit"} and type(t["min"]) is int
                and type(t["max"]) is int and 0 <= t["min"] <= t["max"] <= 365
                and t["unit"] in ("day","week","month"), "deliveryTime")
        body["deliveryTime"] = t
    if "useKidImages" in edits:
        photos = row["photo"]
        require(edits["useKidImages"] is True and isinstance(photos,list) and 1 <= len(photos) <= 20, "images")
        body["images"] = [image(url) for url in photos]
        require(all(urlsplit(url).hostname == "mediawarehub.veloxdesk.com" for url in body["images"]), "image_host")
    encode(body)
    return body


def edit_digest(body, linked):
    return fingerprint({"payload":body, "productId":linked["productId"], "productNumber":linked["productNumber"]})
