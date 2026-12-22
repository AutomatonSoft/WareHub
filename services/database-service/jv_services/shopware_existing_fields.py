"""Offline plans for existing SITE JV product fields; never executes a plan."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .shopware_identity import FieldMapping, IdentityState, SiteTarget, _valid_id
from .shopware_payload import ApprovedPrice, GalleryImage, ProductEvidence, _identity, _require_target


@dataclass(frozen=True)
class FieldSnapshot:
    """Complete, same-product evidence from a future authenticated catalog read.

    None means missing evidence. Exclusive field ownership must be established
    separately; neither a channel lookup nor one visibility result implies it.
    """

    target: SiteTarget
    product_id: str
    has_children: bool | None
    exclusive_channel: bool | None
    approved_ownership: frozenset[str]
    prices: tuple[dict, ...] | None = None
    category_ids: tuple[str, ...] | None = None
    gallery: tuple[GalleryImage, ...] | None = None
    cover_id: str | None = None
    main_categories: tuple[tuple[str, str], ...] | None = None


@dataclass(frozen=True)
class ExistingChanges:
    price: ApprovedPrice | None = None
    stock: int | None = None
    approved_reference_update: bool = False
    add_categories: bool = False
    update_main_category: bool = False
    gallery: tuple[GalleryImage, ...] | None = None
    cover_id: str | None = None


@dataclass(frozen=True)
class ExistingFieldPlan:
    target: SiteTarget
    product_id: str
    global_fields: dict[str, Any]
    append_category_ids: tuple[str, ...]
    channel_main_category: str | None
    gallery_positions: tuple[tuple[str, str, int], ...]


def plan_existing_fields(
    *, family: str, site_key: str, targets: Mapping[str, SiteTarget], evidence: ProductEvidence,
    mapping: FieldMapping, snapshot: FieldSnapshot, changes: ExistingChanges,
) -> ExistingFieldPlan:
    target = _require_target(family, site_key, targets, evidence)
    identity = _identity(evidence)
    if (
        identity.state is not IdentityState.LINKED or identity.product is None
        or identity.product.parent_id is not None or snapshot.has_children is not False
        or identity.product.external_id != snapshot.product_id
        or target != mapping.target or target != snapshot.target
    ):
        raise ValueError("Exact linked leaf product and matching snapshot required")

    def require_owner(field: str) -> None:
        if snapshot.exclusive_channel is not True and field not in snapshot.approved_ownership:
            raise ValueError("Global field ownership is unverified")

    fields: dict[str, Any] = {}
    categories: tuple[str, ...] = ()
    desired_main = None
    gallery_positions: tuple[tuple[str, str, int], ...] = ()

    if changes.price is not None:
        require_owner("price")
        if snapshot.prices is None:
            raise ValueError("Complete prices required")
        prior = _existing_prices(snapshot.prices)
        wanted = changes.price.fields(target.currency_id)
        existing = next((row for row in prior if row["currencyId"] == target.currency_id), None)
        fields["price"] = [
            wanted if row["currencyId"] == target.currency_id else row for row in prior
        ]
        if existing is None:
            fields["price"].append(wanted)
    if changes.stock is not None:
        if "stock" not in snapshot.approved_ownership:
            raise ValueError("Explicit stock ownership required even on an exclusive channel")
        if type(changes.stock) is not int or not 0 <= changes.stock <= 2**63 - 1:
            raise ValueError("Explicit valid stock required")
        fields["stock"] = changes.stock
    if changes.approved_reference_update:
        require_owner("catalog_references")
        fields.update(manufacturerId=mapping.manufacturer_id, deliveryTimeId=mapping.delivery_time_id)
        # Tax changes affect all gross/net currencies; no existing product tax mutation yet.
    if changes.add_categories or changes.update_main_category:
        existing_categories = _id_set(snapshot.category_ids)
        desired = dict(mapping.categories)
        if changes.add_categories:
            require_owner("categories")
            categories = tuple(value for value in desired.values() if value not in existing_categories)
        if changes.update_main_category:
            channel_rows = snapshot.main_categories
            if channel_rows is None or any(
                not _valid_id(channel) or not _valid_id(value) for channel, value in channel_rows
            ):
                raise ValueError("Complete scoped main category evidence required")
            scoped = [value for channel, value in channel_rows if channel == target.sales_channel_id]
            if len(scoped) > 1:
                raise ValueError("Multiple existing main categories for target channel")
            main = desired[mapping.legacy_main_category]
            if main not in existing_categories and main not in categories:
                raise ValueError("Main category must already be assigned or added in this plan")
            if not scoped or scoped[0] != main:
                desired_main = main

    if changes.gallery is not None or changes.cover_id is not None:
        require_owner("gallery")
        if snapshot.gallery is None:
            raise ValueError("Complete gallery evidence required")
        before = _gallery_links(snapshot.gallery)
        if (
            (snapshot.cover_id is not None and snapshot.cover_id not in before)
            or (before and snapshot.cover_id is None)
        ):
            raise ValueError("Complete existing cover evidence required")
        after = _gallery_links(changes.gallery) if changes.gallery is not None else before
        if any(after.get(link) != media for link, media in before.items()):
            raise ValueError("Existing ProductMedia associations must not be removed or repointed")
        if changes.gallery is not None:
            gallery_positions = tuple((link, media, pos) for pos, (link, media) in enumerate(after.items()))
        if changes.cover_id is not None:
            if changes.cover_id not in after:
                raise ValueError("Cover must reference a preserved or added ProductMedia link")
            fields["coverId"] = changes.cover_id

    return ExistingFieldPlan(target, snapshot.product_id, fields, categories, desired_main, gallery_positions)


def _id_set(values: tuple[str, ...] | None) -> frozenset[str]:
    if values is None or any(not _valid_id(value) for value in values) or len(set(values)) != len(values):
        raise ValueError("Complete unambiguous association evidence required")
    return frozenset(values)


def _gallery_links(items: tuple[GalleryImage, ...]) -> dict[str, str]:
    links: dict[str, str] = {}
    used_media = set()
    for image in items:
        if (
            not _valid_id(image.product_media_id) or not _valid_id(image.media_id)
            or image.product_media_id in links or image.media_id in used_media
        ):
            raise ValueError("Invalid or ambiguous gallery association")
        links[image.product_media_id] = image.media_id
        used_media.add(image.media_id)
    return links


def _existing_prices(prices: tuple[dict, ...]) -> list[dict]:
    # Only round-trip simple schema-backed price entries. Other currencies or
    # metadata cannot be transformed into an assumed writable representation.
    result = []
    seen = set()
    for row in prices:
        currency = row.get("currencyId")
        if (
            not _valid_id(currency) or currency in seen
            or set(row) != {"currencyId", "gross", "net", "linked"}
        ):
            raise ValueError("Price rows must be complete and safely round-trippable")
        canonical = ApprovedPrice(row["gross"], row["net"], row["linked"]).fields(currency)
        seen.add(currency)
        result.append(canonical)
    return result
