from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
import json

import pytest

from jv_services.shopware_payload import ApprovedPrice
from jv_services.shopware_stage_inactive_create import (
    InactiveScalarCreateResult, ScalarCreateMappings, ShopwareStageInactiveScalarCreator,
    _equivalent_eans, _exact_json, build_inactive_scalar_body, verified_scalar_readback,
)
from jv_services.shopware_stage_read import StageReadError
from test_shopware_localized_pilot_pure import CONTENT, PILOT, TARGET, uid


ARGS = dict(
    pilot=PILOT, target=TARGET, mappings=ScalarCreateMappings(uid(20), uid(21), uid(22), True, Decimal("19"), 2, 5, "day"),
    manufacturer_number="JVM4069943933444", stock=0, content=CONTENT,
    price=ApprovedPrice(Decimal("76.989"), Decimal("64.70"), True),
)


def test_pure_body_is_explicitly_inactive_and_price_exact():
    body = build_inactive_scalar_body(**ARGS)
    assert body["active"] is False and body["stock"] == 0
    assert body["taxId"] == uid(20) and body["deliveryTimeId"] == uid(22)
    assert body["manufacturerNumber"] == ARGS["manufacturer_number"]
    serialized = _exact_json(body)
    assert '"gross":76.989' in serialized and '"net":64.70' in serialized
    assert not ({"categories", "media", "coverId", "mainCategories", "translations", "visibilities"} & body.keys())
    assert set(InactiveScalarCreateResult(PILOT.product_id).deferred) == {
        "categories", "main_categories", "media_and_cover", "channel_visibility",
    }
    readback = json.loads(serialized, parse_float=Decimal)
    assert verified_scalar_readback(body, readback, visibility_total=0)
    assert not verified_scalar_readback(body, readback, visibility_total=1)


@pytest.mark.parametrize("key,wrong", [("active", True), ("stock", False), ("taxId", uid(23)),
                                       ("productNumber", "OTHER"), ("ean", "different")])
def test_inactive_readback_is_exact(key, wrong):
    body = build_inactive_scalar_body(**ARGS)
    actual = deepcopy(body)
    actual[key] = wrong
    assert not verified_scalar_readback(body, actual, visibility_total=0)


def test_no_overbroad_or_ambiguous_pricing_and_ean():
    assert _equivalent_eans(PILOT.ean) == (PILOT.ean, PILOT.ean.zfill(14))
    with pytest.raises(ValueError):
        _equivalent_eans("4069943933445")
    with pytest.raises(ValueError):
        build_inactive_scalar_body(**(ARGS | {"pilot": replace(PILOT, ean="4069943933445")}))
    with pytest.raises(ValueError):
        _exact_json(Decimal("0.00123"))
    with pytest.raises(ValueError):
        ScalarCreateMappings(uid(20), uid(21), uid(22), False)


@pytest.mark.parametrize("app_env, enabled", [("stage", False), ("prod", True), ("", True)])
def test_executable_creator_defaults_disabled(app_env, enabled):
    with pytest.raises(StageReadError, match="shopware_inactive_scalar_create_disabled"):
        ShopwareStageInactiveScalarCreator(app_env=app_env, enabled=enabled)


def test_one_original_currency_price_and_exact_seo_readback():
    from jv_services.shopware_stage_localized import parse_plain_content
    original = parse_plain_content({
        "name": "Original", "description": "Original text", "metaTitle": "SEO",
        "metaDescription": "Summary", "keywords": "a,b",
    })
    payload = build_inactive_scalar_body(**(ARGS | {"content": original}))
    assert len(payload["price"]) == 1 and payload["price"][0]["currencyId"] == TARGET.currency_id
    assert "translations" not in payload and "visibilities" not in payload
    result = json.loads(_exact_json(payload), parse_float=Decimal)
    assert verified_scalar_readback(payload, result, visibility_total=0)
    result.pop("metaTitle")
    assert not verified_scalar_readback(payload, result, visibility_total=0)
