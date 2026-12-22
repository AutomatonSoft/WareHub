"""Offline SITE JV routing and identity checks. No transport or write authority."""

import re
from dataclasses import dataclass
from enum import Enum
from collections.abc import Mapping, Sequence


_UUID = re.compile(r"[0-9a-f]{32}")


def _valid_id(value: object) -> bool:
    return isinstance(value, str) and _UUID.fullmatch(value) is not None and value != "0" * 32


@dataclass(frozen=True)
class SiteTarget:
    instance_key: str
    sales_channel_id: str
    language_id: str
    currency_id: str

    def __post_init__(self) -> None:
        if not self.instance_key or self.instance_key.strip() != self.instance_key:
            raise ValueError("Explicit Shopware instance key required")
        for value in (self.sales_channel_id, self.language_id, self.currency_id):
            if not _valid_id(value):
                raise ValueError("Explicit Shopware IDs required")


def target_for_site(
    family: str, site_key: str, targets: Mapping[str, SiteTarget],
) -> SiteTarget | None:
    """Select only exact SITE JV keys. None does not authorize a fallback write."""
    if family != "JV" or not site_key or site_key.strip() != site_key:
        return None
    return targets.get(site_key)


class IdentityState(str, Enum):
    INVALID_IDENTITY = "invalid_identity"
    UNAVAILABLE = "unavailable"
    NOT_FOUND = "not_found"
    UNLINKED = "unlinked"
    LINKED = "linked"
    CONFLICT = "conflict"
    AMBIGUOUS = "ambiguous"


@dataclass(frozen=True)
class ProductIdentity:
    external_id: str
    product_number: str
    parent_id: str | None = None


@dataclass(frozen=True)
class IdentityResult:
    state: IdentityState
    product: ProductIdentity | None = None


def reconcile_exact_identity(
    *, article_number: str, linked_id: str | None, matches: Sequence[ProductIdentity] | None,
) -> IdentityResult:
    """Assess a complete exact-number search; None means no reliable search result.

    No result, including NOT_FOUND, implies permission to POST or retry.
    """
    if (
        not isinstance(article_number, str)
        or not article_number
        or article_number.strip() != article_number
        or (linked_id is not None and not _valid_id(linked_id))
    ):
        return IdentityResult(IdentityState.INVALID_IDENTITY)
    if matches is None:
        return IdentityResult(IdentityState.UNAVAILABLE)
    if any(
        item.product_number != article_number
        or not _valid_id(item.external_id)
        or (item.parent_id is not None and not _valid_id(item.parent_id))
        for item in matches
    ):
        return IdentityResult(IdentityState.CONFLICT)
    if len(matches) > 1:
        return IdentityResult(IdentityState.AMBIGUOUS)
    if not matches:
        return IdentityResult(IdentityState.CONFLICT if linked_id else IdentityState.NOT_FOUND)
    match = matches[0]
    if linked_id is not None and linked_id != match.external_id:
        return IdentityResult(IdentityState.CONFLICT)
    return IdentityResult(IdentityState.LINKED if linked_id else IdentityState.UNLINKED, match)
