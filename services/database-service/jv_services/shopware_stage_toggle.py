"""One pinned JV/Sofort Stage visibility or exclusive active-state operation."""
from dataclasses import dataclass
from typing import Literal

from .shopware_identity import _valid_id
from .shopware_stage_read import StageReadError


@dataclass(frozen=True)
class TogglePlan:
    method: Literal["PATCH", "POST", "DELETE"]
    path: str
    payload: dict | None
    expected_active: bool
    expected_links: tuple[tuple[str, str, int], ...]


def plan_toggle(*, product_id: str, channel_id: str, visibility_id: str, current_active: bool,
                current_links: tuple[tuple[str, str, int], ...], desired_active: bool,
                mode: str, visibility: int, scoped_aliases_approved: bool) -> TogglePlan:
    if (
        not all(_valid_id(value) for value in (product_id, channel_id, visibility_id))
        or type(current_active) is not bool or type(desired_active) is not bool
        or scoped_aliases_approved is not True or type(visibility) is not int or visibility not in (10, 20, 30)
        or mode not in ("exclusive_global", "shared_visibility")
        or any(not _valid_id(i) or not _valid_id(s) or type(v) is not int or v not in (10, 20, 30)
               for i, s, v in current_links)
        or len({i for i, _, _ in current_links}) != len(current_links)
        or len({s for _, s, _ in current_links}) != len(current_links)
    ):
        raise StageReadError("shopware_toggle_evidence_unverified")
    target = [link for link in current_links if link[1] == channel_id]
    others = [link for link in current_links if link[1] != channel_id]
    expected = (visibility_id, channel_id, visibility)
    if mode == "exclusive_global":
        if target != [expected] or others or current_active == desired_active:
            raise StageReadError("shopware_global_active_exclusivity_unverified")
        return TogglePlan("PATCH", f"/api/product/{product_id}", {"active": desired_active},
                          desired_active, tuple(sorted(current_links)))
    if not others or current_active is not True:
        raise StageReadError("shopware_shared_visibility_requires_active_shared_product")
    if desired_active:
        if target or any(item[0] == visibility_id for item in others):
            raise StageReadError("shopware_target_visibility_not_absent")
        return TogglePlan("POST", "/api/product-visibility", {
            "id": visibility_id, "productId": product_id, "salesChannelId": channel_id, "visibility": visibility,
        }, True, tuple(sorted([*others, expected])))
    if target != [expected]:
        raise StageReadError("shopware_visibility_ownership_not_exact")
    # This deletes exactly one product_visibility row, never a product.
    return TogglePlan("DELETE", f"/api/product-visibility/{visibility_id}", None, True, tuple(sorted(others)))


def toggle_readback_matches(plan: TogglePlan, *, active: object, links: tuple[tuple[str, str, int], ...]) -> bool:
    return active is plan.expected_active and tuple(sorted(links)) == plan.expected_links
