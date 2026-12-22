import pytest

from jv_services.shopware_legacy_guard import legacy_jv_toggle_blocked, use_shopware_read
from jv_services.shopware_stage_read import StageReadError
from jv_services.shopware_stage_toggle import plan_toggle, toggle_readback_matches


def uid(n):
    return f"{n:032x}"


PRODUCT, CHANNEL, VISIBILITY, OTHER_CHANNEL, OTHER_LINK = (uid(i) for i in range(1, 6))
OWN = (VISIBILITY, CHANNEL, 30)
OTHER = (OTHER_LINK, OTHER_CHANNEL, 20)


def plan(**override):
    return plan_toggle(**({
        "product_id": PRODUCT, "channel_id": CHANNEL, "visibility_id": VISIBILITY, "current_active": True,
        "current_links": (OWN,), "desired_active": False, "mode": "exclusive_global", "visibility": 30,
        "scoped_aliases_approved": True,
    } | override))


def test_exclusive_product_only_patches_active_and_preserves_link():
    off = plan()
    assert off.method == "PATCH" and off.path == f"/api/product/{PRODUCT}" and off.payload == {"active": False}
    assert toggle_readback_matches(off, active=False, links=(OWN,))
    assert not toggle_readback_matches(off, active=False, links=())
    on = plan(current_active=False, desired_active=True)
    assert on.payload == {"active": True}


def test_shared_product_never_patches_active_or_deletes_product():
    off = plan(mode="shared_visibility", current_links=(OWN, OTHER))
    assert off.method == "DELETE" and off.path == f"/api/product-visibility/{VISIBILITY}"
    assert off.payload is None and toggle_readback_matches(off, active=True, links=(OTHER,))
    assert not toggle_readback_matches(off, active=False, links=(OTHER,))
    on = plan(mode="shared_visibility", current_links=(OTHER,), desired_active=True)
    assert on.method == "POST" and on.path == "/api/product-visibility"
    assert toggle_readback_matches(on, active=True, links=(OTHER, OWN))
    assert not toggle_readback_matches(on, active=True, links=(OWN,))


@pytest.mark.parametrize("overrides", [
    {"current_links": (OWN, OTHER)}, {"current_links": ((uid(6), CHANNEL, 30),)},
    {"scoped_aliases_approved": False}, {"current_active": False}, {"current_links": ()},
    {"mode": "shared_visibility"}, {"mode": "shared_visibility", "current_links": (OWN, OTHER), "desired_active": True},
    {"mode": "shared_visibility", "current_links": ((VISIBILITY, CHANNEL, 10), OTHER)},
])
def test_rejects_ambiguous_wrong_alias_duplicate_or_noop_state(overrides):
    with pytest.raises(StageReadError):
        plan(**overrides)


def test_read_and_toggle_opt_ins_are_stage_only_default_off_and_exact_site(monkeypatch):
    monkeypatch.setenv("APP_ENV", "stage")
    monkeypatch.delenv("JV_SHOPWARE_STAGE_READ_SITE_KEYS", raising=False)
    monkeypatch.delenv("JV_SHOPWARE_STAGE_MIGRATED_SITE_KEYS", raising=False)
    monkeypatch.delenv("JV_SHOPWARE_STAGE_TOGGLE_ENABLED", raising=False)
    assert not use_shopware_read("JV", "JV_DE")
    assert not legacy_jv_toggle_blocked("JV_DE")
    monkeypatch.setenv("JV_SHOPWARE_STAGE_READ_SITE_KEYS", "JV_DE,JV_CO_UK")
    assert use_shopware_read("JV", "JV_DE")
    assert use_shopware_read("JV", None)  # ambiguous must go through the no-fallback branch
    assert not use_shopware_read("JV", "JV_AT")
    assert not use_shopware_read("XL", "JV_DE")
    monkeypatch.setenv("JV_SHOPWARE_STAGE_TOGGLE_ENABLED", "1")
    monkeypatch.setenv("JV_SHOPWARE_STAGE_PINNED_TOGGLE", '{"pilot":{"site_key":"JV_DE"}}')
    assert legacy_jv_toggle_blocked("JV_DE")
    assert not legacy_jv_toggle_blocked("JV_AT")
    monkeypatch.setenv("APP_ENV", "prod")
    assert not legacy_jv_toggle_blocked("JV_DE")
    assert not use_shopware_read("JV", "JV_DE")
