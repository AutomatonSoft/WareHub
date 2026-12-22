"""Evidence-only projection for one real WareHub CREATE; no route or I/O."""
from __future__ import annotations

import hmac
import re
from dataclasses import dataclass
from typing import Literal

from ..infra.temuflow_client import CommandKeyReadback
from ..infra.temuflow_system_claim import SystemIntakeClaim


RealState = Literal["unknown", "intake_rejected", "accepted", "preparing", "blocked",
                    "awaiting_confirmation", "create_rejected", "create_confirmed"]
BuyerVisibility = Literal["unknown", "not_proven"]
_REQUEST_STATES = {"NOT_SENT", "RESERVED", "ACCEPTED", "REJECTED", "UNKNOWN", "MOCK_ONLY"}
_PREPARING = {"QUEUED", "PREPARING", "READY", "AWAITING_AUTHORIZATION"}
_BLOCKER = re.compile(r"[A-Z][A-Z_0-9]{0,79}(?:@[A-Za-z0-9_.\[\]-]{1,100})?")
_GOODS_ID = re.compile(r"[1-9][0-9]{0,49}")


@dataclass(frozen=True)
class RealPublicationStatus:
    state: RealState = "unknown"
    buyer_visibility: BuyerVisibility = "unknown"
    temu_reports_active: bool = False
    blockers: tuple[str, ...] = ()


def _positive_version(value: object, expected: int) -> bool:
    return type(value) is int and value == expected


def project_real_publication(
    claim: SystemIntakeClaim, *, exact_command: CommandKeyReadback | None, product: object,
) -> RealPublicationStatus:
    """Command evidence must come from GET by the exact claim key, never HTTP 202."""
    unknown = RealPublicationStatus()
    if exact_command is None or not hmac.compare_digest(exact_command.request_fingerprint, claim.request_fingerprint):
        return unknown
    if exact_command.status in ("REJECTED", "CONTRACT_UNAVAILABLE"):
        return RealPublicationStatus("intake_rejected")
    if exact_command.status != "ACCEPTED" or not isinstance(product, dict):
        return unknown
    if (
        product.get("external_product_id") != claim.external_product_id
        # This seam models the one-shot initial CREATE wire version/revision only.
        or not _positive_version(product.get("version"), 1)
        or not _positive_version(product.get("revision"), 1)
    ):
        return unknown
    publication, processing, identifiers = (product.get(name) for name in ("publication", "processing", "identifiers"))
    if not all(isinstance(part, dict) for part in (publication, processing, identifiers)):
        return unknown
    mode, stage, request = processing.get("mode"), processing.get("state"), publication.get("temu_request")
    readback = publication.get("create_readback")
    versions, preparation, command, review = (
        publication.get(name) for name in ("versions", "preparation", "command", "manual_review")
    )
    if (
        processing.get("mock") is not False or publication.get("mock") is not False
        or mode not in ("none", "real") or not isinstance(stage, str)
        or not isinstance(request, str) or request not in _REQUEST_STATES or request == "MOCK_ONLY"
        or readback not in ("NOT_CONFIRMED", "CONFIRMED")
        # v1.3 provides no proof of buyer visibility, so unknown/positive is contract-invalid.
        or publication.get("buyer_visibility") != "NOT_PROVEN"
        or product.get("listing_state") not in ("unknown", "rejected")
        or identifiers.get("external_product_id") != claim.external_product_id
        or not all(isinstance(part, dict) for part in (versions, preparation, command, review))
        or command.get("state") != "ACCEPTED" or not _positive_version(command.get("version"), 1)
        or not _positive_version(versions.get("accepted_version"), 1)
        or not _positive_version(versions.get("accepted_revision"), 1)
        or review.get("required") is not False or request == "UNKNOWN" or stage == "UNKNOWN_OUTCOME"
    ):
        return unknown
    if readback == "CONFIRMED":
        goods = identifiers.get("temu_goods_id")
        if (
            mode != "real" or request != "ACCEPTED" or stage not in ("CREATE_CONFIRMED", "ACTIVE_CONFIRMED")
            or not _positive_version(versions.get("applied_version"), 1)
            or publication.get("shop_ownership") != "CONFIRMED"
            or not isinstance(goods, str) or not _GOODS_ID.fullmatch(goods)
            or product["listing_state"] != "unknown"
            or publication.get("storefront") not in ("NOT_CONFIRMED", "ACTIVE_REPORTED")
        ):
            return unknown
        active = publication["storefront"] == "ACTIVE_REPORTED"
        if active != (stage == "ACTIVE_CONFIRMED"):
            return unknown
        return RealPublicationStatus("create_confirmed", "not_proven", temu_reports_active=active)
    if versions.get("applied_version") is not None or publication.get("storefront") != "NOT_CONFIRMED":
        return unknown
    if mode == "real" and request == "REJECTED" and stage == "REJECTED" and product["listing_state"] == "rejected":
        return RealPublicationStatus("create_rejected", "not_proven")
    if product["listing_state"] != "unknown":
        return unknown
    if mode == "real" and (request, stage) in {
        ("RESERVED", "SENDING"), ("ACCEPTED", "ACCEPTED_BY_TEMU"), ("ACCEPTED", "AWAITING_RECONCILIATION"),
    }:
        return RealPublicationStatus("awaiting_confirmation", "not_proven")
    if mode == "none" and request == "NOT_SENT":
        if preparation.get("state") == "BLOCKED" and stage == "BLOCKED_BY_VALIDATION":
            raw = preparation.get("blockers")
            codes = tuple(item for item in raw[:30] if isinstance(item, str) and _BLOCKER.fullmatch(item)) if isinstance(raw, list) else ()
            return RealPublicationStatus("blocked", "not_proven", blockers=codes)
        if stage in _PREPARING and preparation.get("state") in ("NOT_PREPARED", "READY"):
            return RealPublicationStatus("preparing", "not_proven")
        if stage == "ACCEPTED" and preparation.get("state") == "NOT_PREPARED":
            return RealPublicationStatus("accepted", "not_proven")
    return unknown
