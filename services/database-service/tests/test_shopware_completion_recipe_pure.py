import pytest

from jv_services.shopware_legacy_guard import legacy_jv_write_blocked
from jv_services.shopware_stage_completion_recipe import parse_completion_recipe
from test_shopware_localized_pilot_pure import PILOT, uid


PLAN = {
    "categories": [uid(10), uid(11)], "main_id": uid(12), "main_category_id": uid(10),
    "media": [{"id": uid(13), "media_id": uid(14)}, {"id": uid(15), "media_id": uid(16)}],
    "cover_id": uid(13), "locales": [
        {"language_id": uid(17), "locale": "fr-FR", "domain": PILOT.domain + "/fr",
         "name": "Armoire", "description": "Texte"},
    ],
    "channel_domains": [PILOT.domain, PILOT.domain + "/fr"], "visibility_id": uid(18), "visibility": 30,
}


def test_ordered_config_never_contains_activation_step():
    recipe = parse_completion_recipe(PLAN, pilot=PILOT)
    assert recipe.steps == ("categories", "main_category", "ordered_media", "cover",
                            f"language:{uid(17)}", "channel_visibility")
    assert recipe.ordered_media == ((uid(13), uid(14)), (uid(15), uid(16)))
    assert recipe.cover_id == uid(13)


@pytest.mark.parametrize("invalid", [
    {"cover_id": uid(15)}, {"main_category_id": uid(98)},
    {"media": [{"id": uid(13), "media_id": uid(14)}, {"id": uid(16), "media_id": uid(14)}]},
    {"locales": [PLAN["locales"][0] | {"domain": "https://outside.example.invalid"}]},
    {"visibility": True}, {"channel_domains": [PILOT.domain + "/fr"]}, {"activate": True},
])
def test_incomplete_conflicting_or_activation_recipe_denied(invalid):
    with pytest.raises(ValueError):
        parse_completion_recipe(PLAN | invalid, pilot=PILOT)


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
    monkeypatch.setenv("APP_ENV", "prod")
    assert not legacy_jv_write_blocked("JV", "JV_DE")
