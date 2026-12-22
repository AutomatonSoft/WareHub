from dataclasses import replace
import json

import pytest

from jv_services.shopware_identity import SiteTarget
from jv_services.shopware_stage_localized import LocalizedPilot, _localized_body, _localized_packet, parse_original_content
from jv_services.shopware_stage_read import StageReadError


def uid(n):
    return f"{n:032x}"


PILOT = LocalizedPilot(
    "JV_DE", "https://www.example.invalid", uid(1), uid(2), uid(3), "de-DE", "EUR", "JV-100",
    "4069943933444", uid(4), True,
)
TARGET = SiteTarget("shopware-stage-jv", uid(1), uid(2), uid(3))
PRODUCT = {"id": uid(4), "productNumber": "JV-100", "ean": PILOT.ean, "parentId": None, "childCount": 0}
VISIBILITY = {"productId": uid(4), "salesChannelId": uid(1), "visibility": 30}
CONTENT = parse_original_content({"name": "Kleiderschrank", "description": "Artikeltext"})


def test_only_localized_fields_are_in_exact_packet():
    packet = _localized_packet(PILOT, TARGET, PRODUCT, VISIBILITY, CONTENT)
    assert json.loads(_localized_body(packet, PILOT)) == {"name": "Kleiderschrank", "description": "Artikeltext"}
    with pytest.raises(StageReadError):
        _localized_body(replace(packet, language_id=uid(5)), PILOT)


@pytest.mark.parametrize("product,scope", [
    (PRODUCT | {"childCount": True}, VISIBILITY), (PRODUCT | {"childCount": 1}, VISIBILITY),
    (PRODUCT | {"parentId": uid(5)}, VISIBILITY), (PRODUCT | {"ean": "other"}, VISIBILITY),
    (PRODUCT | {"productNumber": "other"}, VISIBILITY), (PRODUCT, VISIBILITY | {"salesChannelId": uid(5)}),
])
def test_rejects_unlinked_wrong_scope_and_variants(product, scope):
    with pytest.raises(StageReadError):
        _localized_packet(PILOT, TARGET, product, scope, CONTENT)


@pytest.mark.parametrize("body", [
    {"name": "Kleiderschrank", "description": "<script>not text</script>"},
    {"name": "Kleiderschrank", "description": "text", "taxId": uid(1)},
    {"name": "Kleiderschrank", "description": ""},
])
def test_rejects_all_other_product_fields_instead_of_dropping_them(body):
    with pytest.raises(ValueError):
        parse_original_content(body)


def test_preserves_exact_inert_original_html_and_entities():
    html = '<p><strong>Größe</strong> &lt; 20 cm<br /></p><a href="https://example.invalid/docs">Details</a>'
    content = parse_original_content({"name": "Kleiderschrank", "description": html})
    assert content.fields()["description"] == html


@pytest.mark.parametrize("html", [
    '<p onclick="alert(1)">x</p>', '<a href="java&#x73;cript:alert(1)">x</a>', '<svg><path/></svg>',
    '<p style="color: red">x</p>', '<img src="https://example.invalid/p.png">', '<p><b>x</p></b>',
    '<iframe src="https://example.invalid/">x</iframe>', '<!-- content -->text', '<p>incomplete',
])
def test_unsafe_or_unsupported_html_is_rejected_not_stripped(html):
    with pytest.raises(ValueError):
        parse_original_content({"name": "Kleiderschrank", "description": html})
