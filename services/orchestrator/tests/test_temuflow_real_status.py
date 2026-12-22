from copy import deepcopy
from dataclasses import replace
from uuid import UUID

import pytest

from src.sofort_orchestrator.application.temuflow_real_status import project_real_publication
from src.sofort_orchestrator.infra.temuflow_client import CommandKeyReadback
from src.sofort_orchestrator.infra.temuflow_system_claim import SystemIntakeClaim


CLAIM = SystemIntakeClaim("test-key", b"{}", "wh-stage:kid:1", 8, "a" * 64)
COMMAND = CommandKeyReadback(UUID("229fcaa3-5b28-4c7d-ad89-174a781ae4fa"), "ACCEPTED", "a" * 64)


def product(state="ACCEPTED", mode="none", request="NOT_SENT"):
    return {
        "external_product_id": CLAIM.external_product_id, "version": 1, "revision": 1, "listing_state": "unknown",
        "identifiers": {"external_product_id": CLAIM.external_product_id, "temu_goods_id": None},
        "processing": {"state": state, "mode": mode, "mock": False},
        "publication": {
            "command": {"state": "ACCEPTED", "version": 1},
            "versions": {"accepted_version": 1, "accepted_revision": 1, "applied_version": None},
            "preparation": {"state": "NOT_PREPARED", "blockers": []},
            "mock": False, "temu_request": request, "create_readback": "NOT_CONFIRMED",
            "shop_ownership": "UNCONFIRMED", "storefront": "NOT_CONFIRMED", "buyer_visibility": "NOT_PROVEN",
            "manual_review": {"required": False},
        },
    }


def confirmed(active=True):
    result = product("ACTIVE_CONFIRMED" if active else "CREATE_CONFIRMED", "real", "ACCEPTED")
    result["publication"].update(create_readback="CONFIRMED", shop_ownership="CONFIRMED",
                                 storefront="ACTIVE_REPORTED" if active else "NOT_CONFIRMED")
    result["publication"]["versions"]["applied_version"] = 1
    result["identifiers"]["temu_goods_id"] = "609000000000000"
    return result


@pytest.mark.parametrize("evidence", [None, replace(COMMAND, request_fingerprint="b" * 64), replace(COMMAND, status="RECEIVED")])
def test_http_acceptance_and_uncorrelated_command_are_not_real_evidence(evidence):
    assert project_real_publication(CLAIM, exact_command=evidence, product=confirmed()).state == "unknown"


def test_known_states_and_blockers_are_distinct():
    assert project_real_publication(CLAIM, exact_command=COMMAND, product=product()).state == "accepted"
    assert project_real_publication(CLAIM, exact_command=COMMAND, product=product("PREPARING")).state == "preparing"
    waiting = product("AWAITING_RECONCILIATION", "real", "ACCEPTED")
    assert project_real_publication(CLAIM, exact_command=COMMAND, product=waiting).state == "awaiting_confirmation"
    blocked = product("BLOCKED_BY_VALIDATION")
    blocked["publication"]["preparation"] = {"state": "BLOCKED", "blockers": ["REQUIRED@product.title", "not a safe code"]}
    report = project_real_publication(CLAIM, exact_command=COMMAND, product=blocked)
    assert report.state == "blocked" and report.blockers == ("REQUIRED@product.title",)
    assert project_real_publication(
        CLAIM, exact_command=replace(COMMAND, status="REJECTED"), product=None,
    ).state == "intake_rejected"


@pytest.mark.parametrize("active", [False, True])
def test_exact_create_readback_does_not_prove_buyer_visibility(active):
    report = project_real_publication(CLAIM, exact_command=COMMAND, product=confirmed(active))
    assert report.state == "create_confirmed"
    assert report.buyer_visibility == "not_proven"
    assert report.temu_reports_active is active


@pytest.mark.parametrize("section,key,value", [
    ("product", "version", 2), ("product", "revision", True), ("product", "listing_state", "live"),
    ("processing", "mode", "mock"), ("processing", "state", "UNKNOWN_OUTCOME"),
    ("publication", "mock", True), ("publication", "create_readback", "MOCK_VERIFIED"),
    ("publication", "buyer_visibility", "CONFIRMED"), ("publication", "temu_request", "UNKNOWN"),
    ("publication", "shop_ownership", "UNCONFIRMED"), ("identifiers", "temu_goods_id", None),
    ("versions", "applied_version", 2), ("product", "external_product_id", "other"),
])
def test_unknown_mock_stale_and_unsupported_visibility_fail_closed(section, key, value):
    data = deepcopy(confirmed())
    target = data if section == "product" else data["publication"][section] if section == "versions" else data[section]
    target[key] = value
    report = project_real_publication(CLAIM, exact_command=COMMAND, product=data)
    assert report.state == "unknown" and report.buyer_visibility == "unknown"
    assert not report.temu_reports_active
