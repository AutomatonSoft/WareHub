"""One bounded additive association packet at a time; no product activation."""
from dataclasses import replace

from .shopware_identity import _valid_id
from .shopware_stage_completion_transport import read_links, scoped_request, verify_channel_aliases
from .shopware_stage_inactive_create import _exact_product_http
from .shopware_stage_read import Resource, StageReadError
from .shopware_stage_targets import read_stage_site_targets


def current_inactive(reader, pilot, bearer):
    row = reader._detail_with_bearer(bearer, Resource.PRODUCT, pilot.product_id)
    if (row.get("productNumber") != pilot.article or row.get("ean") != pilot.ean or row.get("active") is not False
            or "parentId" not in row or row["parentId"] is not None
            or type(row.get("childCount")) is not int or row["childCount"] != 0):
        raise StageReadError("shopware_completion_requires_same_inactive_leaf")
    return row


def packet_and_readback(step, reader, bearer, pilot, recipe):
    product_path = f"/api/product/{pilot.product_id}"
    before = current_inactive(reader, pilot, bearer)
    language = pilot.language_id

    def links(resource):
        return read_links(resource, pilot=pilot, bearer=bearer)

    def assert_new(entity, identifier):
        scoped_request(f"/api/{entity}/{identifier}", method="GET", pilot=pilot, bearer=bearer, language=language)

    if step == "categories":
        current = before.get("categoryIds")
        if not isinstance(current, list) or not all(_valid_id(item) for item in current):
            raise StageReadError("shopware_category_set_unverified")
        for item in recipe.categories:
            if reader._detail_with_bearer(bearer, Resource.CATEGORY, item).get("active") is not True:
                raise StageReadError("shopware_reference_category_not_active")
        expected = set(current) | set(recipe.categories)
        # Send all known existing identities as well, not category records/name edits.
        patch = {"categories": [{"id": item} for item in sorted(expected)]}
        return "PATCH", product_path, patch, language, (
            lambda: set(current_inactive(reader, pilot, bearer).get("categoryIds") or ()) == expected
        )
    if step == "main_category":
        if recipe.main_category_id not in (before.get("categoryIds") or []):
            raise StageReadError("shopware_main_category_not_assigned")
        prior = links(Resource.MAIN_CATEGORY)
        if any(row.get("salesChannelId") == pilot.sales_channel_id for row in prior):
            raise StageReadError("shopware_existing_main_category_requires_review")
        assert_new("main-category", recipe.main_id)
        expected = {"id": recipe.main_id, "productId": pilot.product_id,
                    "categoryId": recipe.main_category_id, "salesChannelId": pilot.sales_channel_id}
        return "POST", "/api/main-category", expected, language, (
            lambda: {row["id"]: row for row in links(Resource.MAIN_CATEGORY)}
            == {row["id"]: row for row in [*prior, expected]}
        )
    if step == "ordered_media":
        if links(Resource.PRODUCT_MEDIA):
            raise StageReadError("shopware_existing_media_requires_review")
        expected = []
        for position, (link, media) in enumerate(recipe.ordered_media):
            if reader._detail_with_bearer(bearer, Resource.MEDIA, media).get("hasFile") is not True:
                raise StageReadError("shopware_media_file_unverified")
            assert_new("product-media", link)
            expected.append({"id": link, "productId": pilot.product_id, "mediaId": media, "position": position})
        return "PATCH", product_path, {"media": expected}, language, (
            lambda: {row["id"]: row for row in links(Resource.PRODUCT_MEDIA)}
            == {row["id"]: row for row in expected}
        )
    if step == "cover":
        rows = links(Resource.PRODUCT_MEDIA)
        if (not any(item["id"] == recipe.cover_id and item.get("position") == 0 for item in rows)
                or before.get("coverId") not in (None, recipe.cover_id)):
            raise StageReadError("shopware_cover_unverified")
        return "PATCH", product_path, {"coverId": recipe.cover_id}, language, (
            lambda: current_inactive(reader, pilot, bearer).get("coverId") == recipe.cover_id
        )
    if step.startswith("language:"):
        language, locale, domain, fields = next(row for row in recipe.locales if step == f"language:{row[0]}")
        exact, = read_stage_site_targets(reader, {pilot.site_key: domain})
        if (exact.binding.target.sales_channel_id, exact.binding.target.language_id,
                exact.binding.target.currency_id, exact.locale_code, exact.currency_code) != (
            pilot.sales_channel_id, language, pilot.currency_id, locale, pilot.currency_code,
        ):
            raise StageReadError("shopware_translation_binding_unverified")
        translated = replace(pilot, language_id=language, locale_code=locale, domain=domain)
        raw = _exact_product_http(translated, bearer)
        if not isinstance(raw, dict) or raw.get("id") != pilot.product_id or any(
            raw.get(key) not in (None, value) for key, value in fields.items()
        ):
            raise StageReadError("shopware_existing_translated_text_requires_review")

        def verify():
            after = _exact_product_http(translated, bearer)
            return (isinstance(after, dict) and after.get("id") == pilot.product_id
                    and all(after.get(key) == value for key, value in fields.items()))

        return "PATCH", product_path, fields, language, verify
    if step == "channel_visibility":
        verify_channel_aliases(reader, pilot, bearer, recipe.channel_domains)
        if links(Resource.VISIBILITY):
            raise StageReadError("shopware_existing_visibility_requires_review")
        assert_new("product-visibility", recipe.visibility_id)
        expected = {"id": recipe.visibility_id, "productId": pilot.product_id,
                    "salesChannelId": pilot.sales_channel_id, "visibility": recipe.visibility}
        return "POST", "/api/product-visibility", expected, language, lambda: links(Resource.VISIBILITY) == [expected]
    raise StageReadError("shopware_completion_step_unknown")
