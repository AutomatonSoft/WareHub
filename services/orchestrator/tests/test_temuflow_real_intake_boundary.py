from uuid import UUID

import pytest

from src.sofort_orchestrator.application.temuflow_real_intake_boundary import (
    ProviderIntakePreflightUnavailable,
    correlated_readback,
    provisional_ack,
    require_provider_automatic_intake_preflight,
)
from src.sofort_orchestrator.infra.temuflow_client import CommandKeyReadback
from src.sofort_orchestrator.infra.temuflow_system_claim import SystemIntakeClaim


CLAIM = SystemIntakeClaim("not-an-operational-key", b"{}", "wh-stage:kid:1", 8, "a" * 64)
COMMAND = UUID("229fcaa3-5b28-4c7d-ad89-174a781ae4fa")
REPLY = {"command_id": str(COMMAND), "external_product_id": CLAIM.external_product_id, "revision": 1, "version": 1}
LOOKUP = CommandKeyReadback(COMMAND, "ACCEPTED", CLAIM.request_fingerprint)


def test_automatic_intake_preflight_cannot_be_bypassed_with_config_or_http():
    with pytest.raises(ProviderIntakePreflightUnavailable, match="PREFLIGHT_UNAVAILABLE"):
        require_provider_automatic_intake_preflight()


@pytest.mark.parametrize("status,response", [
    (200, REPLY), (503, REPLY), (202, None), (202, REPLY | {"revision": True}),
    (202, REPLY | {"revision": 8}), (202, REPLY | {"external_product_id": "wrong"}),
    (202, REPLY | {"command_id": "wrong"}), (202, REPLY | {"version": True}),
])
def test_no_provisional_ack_for_ambiguous_or_inconsistent_response(status, response):
    assert provisional_ack(CLAIM, http_status=status, response=response) is None


def test_positive_ack_is_not_evidence_until_exact_readback():
    ack = provisional_ack(CLAIM, http_status=202, response=REPLY)
    assert ack is not None and ack.command_id == COMMAND
    assert correlated_readback(CLAIM, acknowledgement=ack, exact_lookup=None) is None
    assert correlated_readback(
        CLAIM, acknowledgement=ack, exact_lookup=CommandKeyReadback(COMMAND, "ACCEPTED", "b" * 64),
    ) is None
    assert correlated_readback(
        CLAIM, acknowledgement=ack,
        exact_lookup=CommandKeyReadback(UUID("628cf460-a475-4145-b193-79bcc1171a89"), "ACCEPTED", "a" * 64),
    ) is None
    assert correlated_readback(CLAIM, acknowledgement=ack, exact_lookup=LOOKUP) == LOOKUP
    assert correlated_readback(CLAIM, acknowledgement=None, exact_lookup=LOOKUP) == LOOKUP
