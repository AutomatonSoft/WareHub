import pytest

from jv_services.shopware_legacy_guard import legacy_jv_write_blocked
from jv_services.shopware_stage_completion_recipe import parse_completion_recipe
from test_shopware_localized_pilot_pure import PILOT, uid


DE = {"key": "JV_DE", "domain": PILOT.domain, "channel_id": uid(31), "currency_id": uid(32), "currency": "EUR",
      "main_id": uid(12), "main_category_id": uid(10), "visibility_id": uid(18), "visibility": 30,
      "channel_domains": [PILOT.domain, PILOT.domain + "/de"]}
SAME = DE | {"key": "JV_DE_ALIAS", "domain": PILOT.domain + "/de"}
UK = {"key": "JV_CO_UK", "domain": "https://jvfurniture.example.invalid", "channel_id": uid(51),
      "currency_id": uid(52), "currency": "GBP", "main_id": uid(53), "main_category_id": uid(10),
      "visibility_id": uid(54), "visibility": 30, "channel_domains": ["https://jvfurniture.example.invalid"]}
PLAN = {
    "categories": [uid(10), uid(11)],
    "media": [{"id": uid(13), "media_id": uid(14)}, {"id": uid(15), "media_id": uid(16)}],
    "cover_id": uid(13), "storefronts": [DE, SAME, UK],
}


def test_one_card_assigns_exact_channels_once_with_no_translation_or_currency_steps():
    recipe = parse_completion_recipe(PLAN, pilot=PILOT, selected_keys=["JV_DE_ALIAS", "JV_CO_UK", "JV_DE"])
    assert recipe.selected_keys == ("JV_CO_UK", "JV_DE", "JV_DE_ALIAS")
    assert [entry.currency for entry in recipe.channels] == ["EUR", "GBP"]
    assert recipe.steps == ("categories", f"main_category:{uid(31)}", f"main_category:{uid(51)}",
                            "ordered_media", "cover", f"visibility:{uid(31)}", f"visibility:{uid(51)}")
    assert recipe.ordered_media == ((uid(13), uid(14)), (uid(15), uid(16)))
    assert recipe.cover_id == uid(13)


@pytest.mark.parametrize("invalid", [
    {"cover_id": uid(15)}, {"locales": []}, {"activate": True},
    {"media": [{"id": uid(13), "media_id": uid(14)}, {"id": uid(16), "media_id": uid(14)}]},
    {"storefronts": [DE, SAME | {"visibility_id": uid(90)}]},
    {"storefronts": [DE, UK | {"main_id": DE["main_id"]}]},
    {"storefronts": [DE | {"channel_domains": [PILOT.domain + "/de"]}]},
])
def test_rejects_incomplete_conflicting_and_legacy_translation_recipe(invalid):
    with pytest.raises(ValueError):
        parse_completion_recipe(PLAN | invalid, pilot=PILOT)


@pytest.mark.parametrize("selection", [[], ["JV_NOT_CONFIGURED"], ["JV_DE", "JV_DE"], [True]])
def test_rejects_unapproved_storefront_selection(selection):
    with pytest.raises(ValueError):
        parse_completion_recipe(PLAN, pilot=PILOT, selected_keys=selection)


def test_legacy_guard_defaults_off_and_does_not_affect_other_markets(monkeypatch):
    monkeypatch.delenv("JV_SHOPWARE_STAGE_MIGRATED_SITE_KEYS", raising=False)
    monkeypatch.setenv("APP_ENV", "stage")
    monkeypatch.setenv("JV_SHOPWARE_STAGE_PROVIDER", "shopware-pinned-create")
    assert not legacy_jv_write_blocked("JV", "JV_DE")
    monkeypatch.setenv("JV_SHOPWARE_STAGE_MIGRATED_SITE_KEYS", "JV_DE,JV_CH")
    assert legacy_jv_write_blocked("JV", "JV_DE")
    assert legacy_jv_write_blocked("JV", None)
    assert not legacy_jv_write_blocked("JV", "JV_AT")
    assert not legacy_jv_write_blocked("XL", "XLMOEBEL_DE")
