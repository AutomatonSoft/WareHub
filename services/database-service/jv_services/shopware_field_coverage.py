"""Reviewable SITE JV legacy field coverage. No fallback conversions or writes."""

MAPPED = {
    "article and EAN": "productNumber and ean remain separate; local integer ID never replaced by a Shopware UUID",
    "regular price": "one approved original gross/net/link in the base currency; Shopware converts for selected storefronts, no WareHub FX or country-specific prices",
    "quantity": "explicit stock, including zero; no legacy default of 1",
    "tax and manufacturer": "approved taxId/rate, manufacturerId and manufacturerNumber",
    "delivery": "exact site/language/legacy delivery-ID UUID, range/unit checked; assignment only if approved product-wide",
    "name, description and SEO": "original-language plain name/description/metaTitle/metaDescription/keywords; Shopware handles translations and existing other-language text is untouched",
    "categories, stores and main rubric": "explicit existing category UUIDs, channel main category and channel visibility",
    "ordered images and cover": "approved existing Media UUIDs and ordered ProductMedia links; no FTP fallback",
    "locale, active and Sofort": "exact original language UUID; selected storefronts share the same product, status remains a separate owner-pinned channel action",
}

UNMAPPED = {
    "HTML and short copy": "plain-text pilot only; no approved sanitizer/representation for bezeichnung, kurzbeschreibung or short_description_real",
    "source_sku, jfsku and source_ean_field": "no approved separate Shopware custom field; productNumber/EAN cannot be repurposed or overwritten",
    "urlkey and historical SEO URLs": "Shopware URL generation is not a proven one-to-one redirect mapping for old URLs",
    "specials, UVP/EVP and prices by group": "missing customer/rule, quantity, list/reference price and expiry mapping",
    "stock_status_id and date_available": "legacy availability and dates are not proven equivalent to stock/sales state or Shopware releaseDate",
    "mwstid and unit fields": "legacy tax/unit numbers need approved UUID mapping; einheitid, grundeinheit and vpe have no approved semantic conversion",
    "preisbasis, preisfilter and automatic translation/FX": "do not infer calculation, rate, translated copy or currency conversion from a legacy toggle",
    "attributes, variants and legacy SEO extras": "no approved PropertyGroup/Option or variant identity mapping; the pilot is leaf-only",
    "new image uploads": "Shopware Media upload, ownership and folder lifecycle not approved; existing Media IDs only",
    "publication and availability": "legacy active/Sofort toggles or a channel visibility record never establish buyer availability",
}
