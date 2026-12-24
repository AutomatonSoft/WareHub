"""New SITE JV scalar plan. No Cosmoshop pricing, units or transport."""
from decimal import Decimal, ROUND_HALF_UP
import re

from .shopware_payload import ApprovedPrice
from .shopware_stage_localized import parse_original_content

_CENT = Decimal("0.01")
_MONEY = re.compile(r"[0-9]{1,10}(?:\.[0-9]{1,2})?")


def linked_price(raw, rate, currency_id):
    if not isinstance(raw, str) or not _MONEY.fullmatch(raw):
        raise ValueError("Exact gross cents required")
    if not isinstance(rate, Decimal) or not rate.is_finite() or not 0 <= rate <= 100:
        raise ValueError("Verified tax rate required")
    gross = Decimal(raw).quantize(_CENT)
    net = (gross / (1 + rate / Decimal(100))).quantize(_CENT, rounding=ROUND_HALF_UP)
    return ApprovedPrice(gross, net, True).fields(currency_id)


def new_site_body(source, *, pilot, mappings):
    required = {"origin", "kid_id", "article", "ean", "name", "description", "stock",
                "gross", "storefronts", "category_ids", "media_ids", "active"}
    if not isinstance(source, dict) or not required <= source.keys() <= required | {"uvp_gross"}:
        raise ValueError("Unrecognized NEW_SITE fields")
    if (source["origin"] != "NEW_SITE" or source["active"] is not False
            or source["article"] != pilot.article or source["ean"] != pilot.ean
            or type(source["kid_id"]) is not int or not 0 < source["kid_id"] < 2**63
            or type(source["stock"]) is not int or not 0 <= source["stock"] <= 10_000_000):
        raise ValueError("Exact new inactive SITE JV product required")
    if not re.fullmatch(r"[0-9]{13}", pilot.ean) or not int(pilot.ean) or sum(
            int(n) * (3 if i % 2 else 1) for i,n in enumerate(reversed(pilot.ean))) % 10:
        raise ValueError("Confirmed standard JV EAN-13 required")
    price = linked_price(source["gross"], mappings.expected_tax_rate, pilot.currency_id)
    if "uvp_gross" in source:
        ref = linked_price(source["uvp_gross"], mappings.expected_tax_rate, pilot.currency_id)
        if ref["gross"] <= price["gross"] or ref["net"] <= price["net"]:
            raise ValueError("UVP must be higher than retail if provided")
        price["listPrice"] = ref
    content = parse_original_content({k: source[k] for k in ("name", "description")})
    return {"id": pilot.product_id, "productNumber": pilot.article, "ean": pilot.ean,
            "active": False, "stock": source["stock"], "name": content.name,
            "description": content.description, "taxId": mappings.tax_id,
            "manufacturerId": mappings.manufacturer_id, "deliveryTimeId": mappings.delivery_time_id,
            "price": [price]}


def matching_new_site_readback(expected, actual):
    if (not isinstance(actual, dict) or actual.get("active") is not False
            or type(actual.get("stock")) is not int
            or any(actual.get(key) != value for key,value in expected.items() if key != "price")):
        return False
    rows = actual.get("price")
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        return False
    row, price = rows[0], expected["price"][0]
    def exact(observed, expected_row):
        return (type(observed.get("linked")) is bool
                and all(type(observed.get(k)) in (int, Decimal) for k in ("gross", "net"))
                and all(observed.get(k) == expected_row[k] for k in ("currencyId", "gross", "net", "linked")))
    if not exact(row,price):
        return False
    actual_uvp = row.get("listPrice")
    if "listPrice" not in price:
        return actual_uvp is None
    return (isinstance(actual_uvp,dict)
            and exact({"currencyId": row["currencyId"], **actual_uvp},price["listPrice"]))
