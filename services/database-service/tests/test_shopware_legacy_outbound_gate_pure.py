from jv_services.shopware_field_coverage import review_unmapped_transmitted_fields


EAN = "4069943933444"
REVIEW = {
    "jfsku": "", "plain_copy": "", "short_copy": "", "legacy_url_key": "",
    "source_ean_field": EAN, "is_sofort": False, "price_basis": "brutto", "price_filter": "default",
    "legacy_unit_id": 6, "legacy_reference_unit_id": 6, "legacy_package_count": 1,
}


def test_approved_known_units_and_regular_price_path_produce_no_blockers():
    assert review_unmapped_transmitted_fields(REVIEW, original_ean=EAN, approved_legacy_units=(6, 6, 1)) == ()
    assert review_unmapped_transmitted_fields(
        REVIEW | {"price_basis": "netto"}, original_ean=EAN, approved_legacy_units=(6, 6, 1),
    ) == ()


def test_real_nonempty_legacy_extras_hold_and_cannot_disappear_silently():
    values = REVIEW | {
        "jfsku": "supplier marker", "short_copy": "Legacy teaser", "legacy_url_key": "old-route",
        "source_ean_field": "different", "is_sofort": True, "price_filter": "alternate",
    }
    assert set(review_unmapped_transmitted_fields(values, original_ean=EAN, approved_legacy_units=(6, 6, 2))) == {
        "jfsku", "short_copy", "legacy_url_key", "source_ean_field", "is_sofort", "price_filter", "legacy_units",
    }
