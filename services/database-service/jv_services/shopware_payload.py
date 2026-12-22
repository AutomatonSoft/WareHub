"""Pure Shopware packet planning. No request dispatch or persistent mutations."""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .shopware_identity import (
    FieldMapping,
    IdentityState,
    ProductIdentity,
    SiteTarget,
    _valid_id,
    reconcile_exact_identity,
    target_for_site,
)


@dataclass(frozen=True)
class ProductEvidence:
    target: SiteTarget
    article: str
    linked_id: str | None
    matches: tuple[ProductIdentity, ...] | None


@dataclass(frozen=True)
class LocalizedContent:
    name: str
    description: str
    meta_title: str | None = None
    meta_description: str | None = None
    keywords: str | None = None

    def fields(self) -> dict[str, str]:
        if not isinstance(self.name, str) or not self.name.strip() or not isinstance(self.description, str):
            raise ValueError("Explicit localized title and description required")
        result = {"name": self.name, "description": self.description}
        for key, value in (
            ("metaTitle", self.meta_title), ("metaDescription", self.meta_description), ("keywords", self.keywords),
        ):
            if value is not None:
                if not isinstance(value, str):
                    raise ValueError("Invalid localized SEO text")
                result[key] = value
        return result


@dataclass(frozen=True)
class ApprovedPrice:
    gross: Decimal
    net: Decimal
    linked: bool

    def fields(self, currency_id: str) -> dict[str, str | Decimal | bool]:
        if type(self.linked) is not bool or any(
            not isinstance(value, Decimal) or not value.is_finite() or value <= 0
            for value in (self.gross, self.net)
        ):
            raise ValueError("Explicit positive gross and net prices required")
        return {"currencyId": currency_id, "gross": self.gross, "net": self.net, "linked": self.linked}


@dataclass(frozen=True)
class GalleryImage:
    media_id: str
    product_media_id: str


@dataclass(frozen=True)
class ProductPacket:
    target: SiteTarget
    product_id: str
    language_id: str
    fields: dict[str, Any]


def _require_target(
    family: str, site_key: str, targets: Mapping[str, SiteTarget], evidence: ProductEvidence,
) -> SiteTarget:
    target = target_for_site(family, site_key, targets)
    if target is None or target != evidence.target:
        raise ValueError("Unrouted or conflicting SITE JV Shopware configuration")
    return target


def _identity(evidence: ProductEvidence):
    return reconcile_exact_identity(
        article_number=evidence.article, linked_id=evidence.linked_id, matches=evidence.matches,
    )


def build_inactive_create(
    *, family: str, site_key: str, targets: Mapping[str, SiteTarget], evidence: ProductEvidence,
    mapping: FieldMapping, product_id: str, ean: str, manufacturer_number: str,
    stock: int, price: ApprovedPrice, content: LocalizedContent, gallery: tuple[GalleryImage, ...],
) -> ProductPacket:
    """Plan a new product only, with no active state or channel publication."""
    target = _require_target(family, site_key, targets, evidence)
    if mapping.target != target or _identity(evidence).state is not IdentityState.NOT_FOUND:
        raise ValueError("An exact, complete unmapped product search is required")
    if not _valid_id(product_id) or type(stock) is not int or not 0 <= stock <= 2**63 - 1:
        raise ValueError("Explicit product ID and stock required")
    if not isinstance(ean, str) or not ean.isascii() or not ean.isdigit() or len(ean) not in {8, 12, 13, 14}:
        raise ValueError("Explicit EAN required, independent of the article number")
    if not isinstance(manufacturer_number, str) or not manufacturer_number.strip():
        raise ValueError("Explicit manufacturer article number required")
    if not gallery or any(not _valid_id(image.media_id) or not _valid_id(image.product_media_id) for image in gallery):
        raise ValueError("Approved staged media and ProductMedia IDs required")
    if len({image.media_id for image in gallery}) != len(gallery) or len({image.product_media_id for image in gallery}) != len(gallery):
        raise ValueError("Duplicate gallery identity")
    categories = dict(mapping.categories)
    return ProductPacket(target, product_id, target.language_id, {
        "id": product_id,
        "productNumber": evidence.article,
        "ean": ean,
        "active": False,
        "stock": stock,
        "taxId": mapping.tax_id,
        "manufacturerId": mapping.manufacturer_id,
        "manufacturerNumber": manufacturer_number,
        "deliveryTimeId": mapping.delivery_time_id,
        "price": [price.fields(target.currency_id)],
        "categories": [{"id": category_id} for category_id in categories.values()],
        "mainCategories": [
            {"salesChannelId": target.sales_channel_id, "categoryId": categories[mapping.legacy_main_category]},
        ],
        "media": [
            {"id": image.product_media_id, "mediaId": image.media_id, "position": position}
            for position, image in enumerate(gallery)
        ],
        "coverId": gallery[0].product_media_id,
        **content.fields(),
    })


def build_localized_patch(
    *, family: str, site_key: str, targets: Mapping[str, SiteTarget], evidence: ProductEvidence,
    content: LocalizedContent, exclusive_language_evidence: bool,
) -> ProductPacket:
    """Plan only localized text changes to an exactly linked, nonvariant product."""
    target = _require_target(family, site_key, targets, evidence)
    identity = _identity(evidence)
    if (
        identity.state is not IdentityState.LINKED or identity.product is None
        or identity.product.parent_id is not None or exclusive_language_evidence is not True
    ):
        raise ValueError("Exact linked product and exclusive language ownership required")
    return ProductPacket(target, identity.product.external_id, target.language_id, content.fields())


@dataclass(frozen=True)
class VisibilityPlan:
    target: SiteTarget
    product_id: str
    visibility_id: str | None
    decision: str
    desired_visibility: int | None = None


def plan_channel_visibility(
    *, family: str, site_key: str, targets: Mapping[str, SiteTarget], evidence: ProductEvidence,
    product_active: bool | None, current_links: tuple[tuple[str, str, int], ...] | None, activate: bool,
) -> VisibilityPlan:
    """Plan decisions only; never deletes links or changes global product state."""
    target = _require_target(family, site_key, targets, evidence)
    identity = _identity(evidence)
    if (
        identity.state is not IdentityState.LINKED or identity.product is None
        or identity.product.parent_id is not None
        or type(product_active) is not bool or type(activate) is not bool or current_links is None
        or any(not _valid_id(cid) or not _valid_id(link) for cid, link, _ in current_links)
    ):
        raise ValueError("Exact product and complete channel evidence required")
    linked = [(link, level) for cid, link, level in current_links if cid == target.sales_channel_id]
    if len(linked) > 1 or (linked and (type(linked[0][1]) is not int or linked[0][1] not in {10, 20, 30})):
        raise ValueError("Conflicting channel visibility")
    link, level = linked[0] if linked else (None, None)
    product_id = identity.product.external_id
    if not activate:
        return VisibilityPlan(
            target, product_id, link, "association_removal_requires_approval" if link else "already_unassigned",
        )
    if not product_active:
        return VisibilityPlan(target, product_id, link, "global_activation_unresolved")
    if level == 30:
        return VisibilityPlan(target, product_id, link, "already_visible")
    return VisibilityPlan(target, product_id, link, "plan_channel_assignment", 30)
