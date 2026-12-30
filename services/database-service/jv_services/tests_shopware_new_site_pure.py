from decimal import Decimal
from types import SimpleNamespace

from .shopware_stage_new_site import matching_new_site_readback, new_site_body

def test_new_site_body_uses_base_gross_without_legacy_or_translations():
    pilot = SimpleNamespace(article="new-unique-article", ean="4006381333931",
                            product_id="a" * 32, currency_id="b" * 32)
    refs = SimpleNamespace(expected_tax_rate=Decimal("19"), tax_id="c" * 32,
                           manufacturer_id="d" * 32, delivery_time_id="e" * 32)
    source = {"origin":"NEW_SITE", "kid_id":900001, "article":pilot.article, "ean":pilot.ean,
              "name":"Name", "description":"<p>Explicit description</p>", "stock":1,
              "gross":"279.99", "uvp_gross":"379", "storefronts":["JV_DE"],
              "category_ids":["f"*32], "media_ids":["1"*32], "active":False}
    body = new_site_body(source, pilot=pilot, mappings=refs)
    assert body["active"] is False and len(body["price"]) == 1
    assert body["price"][0]["net"] == Decimal("235.29")
    assert body["price"][0]["listPrice"]["net"] == Decimal("318.49")
    assert matching_new_site_readback(body, body)
    assert not matching_new_site_readback(body, {**body, "active": True})
    assert set(body).isdisjoint({"unitId","legacy_source_evidence","translations","visibilities"})
    del source["uvp_gross"]
    without = new_site_body(source, pilot=pilot, mappings=refs)
    assert "listPrice" not in without["price"][0]
    assert matching_new_site_readback(without, without)
    for bad in ({"active":True}, {"origin":"COSMOSHOP"}, {"net":"235.29"}, {"ean":"bad"}):
        try:
            new_site_body(source | bad, pilot=pilot, mappings=refs)
        except ValueError:
            continue
        raise AssertionError("accepted wrong origin/identity or active/legacy field")
