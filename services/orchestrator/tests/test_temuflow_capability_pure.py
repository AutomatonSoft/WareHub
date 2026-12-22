from dataclasses import replace

import pytest

from src.sofort_orchestrator.application.temuflow_real_intake_boundary import (
    ProviderIntakePreflightUnavailable,
    require_provider_automatic_intake_preflight,
)
from src.sofort_orchestrator.infra.temuflow_capability import (
    CAPABILITY_PATH,
    CapabilityUnverified,
    ExpectedAutomaticIntakeBinding,
    decode_automatic_intake_capability,
)
from src.sofort_orchestrator.infra.temuflow_client import RealStageTemuflowReadClient, TemuflowError


BINDING = ExpectedAutomaticIntakeBinding(client_id=17, source_id=3, seller_id=39, policy_version=2, enabled=True)
PAYLOAD = {
    "contract_version": "1.3.0", "operation": "create", "client_id": 17, "source_id": 3,
    "seller_id": 39, "scopes": ["products:read", "products:write"], "policy_version": 2, "ready": False,
    "blockers": [
        "AUTOMATIC_PIPELINE_UNVERIFIED", "WORKER_ROLE_UNVERIFIED", "QUEUE_UNVERIFIED",
        "SAFETY_GATES_UNVERIFIED", "SCHEMA_COMPATIBILITY_UNVERIFIED", "OPERATOR_ACTIVATION_UNVERIFIED",
    ],
}


def test_exact_provider_binding_decodes_as_not_ready():
    report = decode_automatic_intake_capability(PAYLOAD, expected=BINDING)
    assert report.binding == BINDING
    assert report.ready is False
    assert report.blockers == tuple(PAYLOAD["blockers"])
    with pytest.raises(ProviderIntakePreflightUnavailable, match="NOT_READY"):
        require_provider_automatic_intake_preflight(report)


@pytest.mark.parametrize("change", [
    {"contract_version": "1.4.0"}, {"operation": "update"}, {"ready": True}, {"ready": 0},
    {"ready": "false"}, {"client_id": 18}, {"source_id": True}, {"seller_id": 40},
    {"policy_version": None}, {"policy_version": 3}, {"scopes": ["products:read"]},
    {"scopes": ["products:read", "products:write", "unknown"]},
    {"scopes": ["products:read", "products:write", "products:read"]},
    {"blockers": []}, {"blockers": PAYLOAD["blockers"] + ["UNKNOWN_FUTURE_BLOCKER"]},
    {"blockers": PAYLOAD["blockers"] + ["WRITE_SCOPE_MISSING"]}, {"extra": "untrusted"},
])
def test_unknown_malformed_or_mismatched_contract_is_closed(change):
    with pytest.raises(CapabilityUnverified):
        decode_automatic_intake_capability(PAYLOAD | change, expected=BINDING)


def test_missing_field_fails_closed():
    without_scope = dict(PAYLOAD)
    without_scope.pop("scopes")
    with pytest.raises(CapabilityUnverified):
        decode_automatic_intake_capability(without_scope, expected=BINDING)


def test_default_binding_does_not_open_network_and_capability_is_get_only():
    client = RealStageTemuflowReadClient(enabled=True, app_env="stage", api_key="not-a-real-credential", timeout=1)
    try:
        with pytest.raises(TemuflowError, match="BINDING_UNAVAILABLE"):
            client.automatic_intake_capability("local-request-id", expected=replace(BINDING, enabled=False))
        with pytest.raises(TemuflowError, match="READ_ONLY"):
            client._request("POST", CAPABILITY_PATH, "local-request-id")
        with pytest.raises(TemuflowError, match="PATH_NOT_ALLOWED"):
            client._request("GET", CAPABILITY_PATH + "?seller=39", "local-request-id")
        assert client.http._client is None
    finally:
        client.close()
