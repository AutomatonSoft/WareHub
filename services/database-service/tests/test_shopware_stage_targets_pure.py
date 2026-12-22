from dataclasses import replace

import pytest

from jv_services.shopware_stage_read import StageReadError
from jv_services.shopware_stage_targets import VerifiedSiteTarget, bind_domains, configured_delivery_id


DE = "https://jvmoebel.de"
FR = "https://jvmeubles.fr"
CH = "https://jvmoebel.ch"
CH_FR = CH + "/fr"


def uuid(index):
    return f"{index:032x}"


def domain(url, channel, language, currency):
    return {"url": url, "salesChannelId": uuid(channel), "languageId": uuid(language), "currencyId": uuid(currency)}


def test_exact_primary_and_locale_routes_never_share_language_by_guess():
    config = {"JV_DE": DE, "JV_FR": FR, "JV_CH": CH, "JV_CH_FR": CH_FR}
    result = bind_domains(config, [domain(DE, 1, 2, 3), domain(FR, 4, 5, 3),
                                  domain(CH, 6, 7, 8), domain(CH_FR, 6, 9, 8)], complete=True)
    assert [item.site_key for item in result] == list(config)
    assert result[0].target.sales_channel_id != result[1].target.sales_channel_id
    assert result[2].target.sales_channel_id == result[3].target.sales_channel_id
    assert result[2].target.language_id != result[3].target.language_id


@pytest.mark.parametrize("selected,rows,complete", [
    ({"JV_DE": DE}, [domain(DE, 1, 2, 3)], False),
    ({"JV_MAIN": "https://main.example.invalid"}, [domain(DE, 1, 2, 3)], True),
    ({"JV_DE": DE}, [domain(DE, 1, 2, 3), domain(DE, 4, 5, 6)], True),
    ({"JV_DE": DE, "JV_MAIN": DE + "/"}, [domain(DE, 1, 2, 3)], True),
    ({"XL_DE": DE}, [domain(DE, 1, 2, 3)], True),
    ({"JV_DE": "https://user@jvmoebel.de"}, [domain(DE, 1, 2, 3)], True),
    ({"JV_DE": DE + "?"}, [domain(DE, 1, 2, 3)], True),
])
def test_incomplete_unsafe_or_ambiguous_mapping_is_blocked(selected, rows, complete):
    with pytest.raises(StageReadError):
        bind_domains(selected, rows, complete=complete)


def test_delivery_only_explicit_site_and_language_binding_including_legacy_zero():
    binding, translated = bind_domains({"JV_CH": CH, "JV_CH_FR": CH_FR},
                                       [domain(CH, 6, 7, 8), domain(CH_FR, 6, 9, 8)], complete=True)
    target = VerifiedSiteTarget(binding, uuid(10), "de-DE", "CHF")
    options = {("JV_CH", uuid(7), 0): uuid(99), ("JV_CH", uuid(7), 7): uuid(98)}
    assert configured_delivery_id(target, 0, options) == uuid(99)
    assert configured_delivery_id(target, 7, options) == uuid(98)
    with pytest.raises(StageReadError):
        configured_delivery_id(replace(target, binding=translated), 0, options)
    with pytest.raises(StageReadError):
        configured_delivery_id(target, True, options)


def test_live_target_wrapper_does_not_silently_replace_main_or_add_france(monkeypatch):
    from jv_services.shopware_stage_targets import read_configured_jv_stage_targets

    monkeypatch.setenv("JV_SITE_KEYS", "JV_DE,JV_MAIN")
    with pytest.raises(StageReadError, match="configured_site_mapping_incomplete_or_extra"):
        read_configured_jv_stage_targets(None, approved_domains={"JV_DE": DE})
    monkeypatch.setenv("JV_SITE_KEYS", "JV_DE")
    with pytest.raises(StageReadError, match="configured_site_mapping_incomplete_or_extra"):
        read_configured_jv_stage_targets(None, approved_domains={"JV_DE": DE, "JV_FR": FR})
