"""One bounded additive association packet at a time; no product activation."""

from .shopware_identity import _valid_id
from .shopware_stage_completion_transport import read_links, scoped_request, verify_channel_aliases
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
    if step.startswith("main_category:"):
        channel = next(entry for entry in recipe.channels if step == f"main_category:{entry.channel_id}")
        if channel.main_category_id not in (before.get("categoryIds") or []):
            raise StageReadError("shopware_main_category_not_assigned")
        prior = links(Resource.MAIN_CATEGORY)
        if any(row.get("salesChannelId") == channel.channel_id for row in prior):
            raise StageReadError("shopware_existing_main_category_requires_review")
        assert_new("main-category", channel.main_id)
        expected = {"id": channel.main_id, "productId": pilot.product_id,
                    "categoryId": channel.main_category_id, "salesChannelId": channel.channel_id}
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
    if step.startswith("visibility:"):
        from dataclasses import replace
        channel = next(entry for entry in recipe.channels if step == f"visibility:{entry.channel_id}")
        exact, = read_stage_site_targets(reader, {channel.key: channel.domain})
        if (exact.binding.target.sales_channel_id, exact.binding.target.currency_id, exact.currency_code) != (
            channel.channel_id, channel.currency_id, channel.currency,
        ):
            raise StageReadError("shopware_selected_storefront_binding_unverified")
        verify_channel_aliases(reader, replace(pilot, sales_channel_id=channel.channel_id), bearer, channel.channel_domains)
        prior = links(Resource.VISIBILITY)
        allowed = {entry.channel_id for entry in recipe.channels}
        if any(row.get("salesChannelId") not in allowed or row.get("salesChannelId") == channel.channel_id for row in prior):
            raise StageReadError("shopware_existing_visibility_requires_review")
        assert_new("product-visibility", channel.visibility_id)
        expected = {"id": channel.visibility_id, "productId": pilot.product_id,
                    "salesChannelId": channel.channel_id, "visibility": channel.visibility}
        return "POST", "/api/product-visibility", expected, language, (
            lambda: {row["id"]: row for row in links(Resource.VISIBILITY)}
            == {row["id"]: row for row in [*prior, expected]}
        )
    raise StageReadError("shopware_completion_step_unknown")
