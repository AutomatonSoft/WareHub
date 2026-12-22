"""Reviewable SITE JV legacy field coverage. No fallback conversions or writes."""

MAPPED = {
    "article and EAN": "productNumber and ean remain separate; local integer ID never replaced by a Shopware UUID",
    "regular price": "one approved original gross/net/link and exact legacy UVP reference in the base currency; Shopware converts, WareHub does not",
    "quantity": "legacy create writes initial stock=1; no ongoing physical stock update",
    "tax and manufacturer": "approved taxId/rate, manufacturerId and manufacturerNumber",
    "delivery": "exact site/language/legacy delivery-ID UUID, range/unit checked; assignment only if approved product-wide",
    "name, description and SEO": "original-language name and safe exact rich HTML/metaTitle/metaDescription/keywords; other-language text untouched",
    "legacy units and package content": "approved exact legacy unit IDs to Shopware unit UUID/code and purchase/reference quantities",
    "categories, stores and main rubric": "explicit existing category UUIDs, channel main category and channel visibility",
    "ordered images and cover": "approved existing Media UUIDs and ordered ProductMedia links; no FTP fallback",
    "locale, active and Sofort": "exact original language UUID; selected storefronts share the same product, status remains a separate owner-pinned channel action",
}

UNMAPPED = {
    "separate short copy": "safe original rich body is supported; no equivalent for separate bezeichnung, kurzbeschreibung or short_description_real",
    "source_sku, jfsku and source_ean_field": "no approved separate Shopware custom field; productNumber/EAN cannot be repurposed or overwritten",
    "urlkey and historical SEO URLs": "Shopware URL generation is not a proven one-to-one redirect mapping for old URLs",
    "specials and prices by group": "not published by the audited Cosmoshop writer; no new groups/tiers or expiry mapping invented",
    "stock_status_id and date_available": "local/HTTP fields, not published by the audited Cosmoshop writer; no fabricated releaseDate",
    "alternate legacy price filtering": "only the known default base-price filter is supported; Shopware handles translation and currency conversion",
    "attributes and variants": "not sent by the audited Cosmoshop writer; no new property-group or variant data inferred",
    "new image uploads": "Shopware Media upload, ownership and folder lifecycle not approved; existing Media IDs only",
    "publication and availability": "legacy active/Sofort toggles or a channel visibility record never establish buyer availability",
}


def review_unmapped_transmitted_fields(value: object, *, original_ean: str, approved_legacy_units: tuple[int, int, int]) -> tuple[str, ...]:
    """Reject known populated legacy fields without an approved equivalent."""
    text_fields = ("jfsku", "plain_copy", "short_copy", "legacy_url_key", "source_ean_field", "price_basis", "price_filter")
    units = ("legacy_unit_id", "legacy_reference_unit_id", "legacy_package_count")
    if (not isinstance(value, dict) or set(value) != {*text_fields, *units, "is_sofort"}
            or type(value["is_sofort"]) is not bool
            or not all(isinstance(value[key], str) and len(value[key]) <= 20000 for key in text_fields)):
        raise ValueError("Complete known legacy source evidence is required")
    blockers = [key for key in ("jfsku", "plain_copy", "short_copy", "legacy_url_key") if value[key].strip()]
    if value["price_filter"].strip() != "default":
        blockers.append("price_filter")
    if value["price_basis"].strip() not in ("brutto", "netto"):
        blockers.append("price_basis")
    if any(type(value[key]) is not int or value[key] != expected for key, expected in zip(units, approved_legacy_units)):
        blockers.append("legacy_units")
    alias = value["source_ean_field"].strip()
    if alias and alias != original_ean:
        blockers.append("source_ean_field")
    if value["is_sofort"]:
        blockers.append("is_sofort")
    return tuple(blockers)
