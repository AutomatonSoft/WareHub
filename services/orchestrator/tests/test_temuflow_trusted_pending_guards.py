from pathlib import Path

import pytest
from fastapi import HTTPException

from src.sofort_orchestrator.api.temuflow_pending_routes import _open_existing_store, _read_configured_policy, settings
from src.sofort_orchestrator.infra.temuflow_warehub_identity import validate_bearer_header


TOKEN = "00000000-0000-0000-0000-000000000001"


def test_accepts_exact_warehub_bearer_shape_only():
    assert validate_bearer_header("Bearer " + TOKEN) == "Bearer " + TOKEN
    for header in ("", TOKEN, "Basic " + TOKEN, "Bearer " + TOKEN + "\n", "Bearer token", "Bearer " + TOKEN + ",x"):
        with pytest.raises(PermissionError):
            validate_bearer_header(header)


@pytest.mark.parametrize("env, enabled", [("prod", True), ("stage", False), ("", True)])
def test_pending_route_stage_and_feature_gate_required(monkeypatch, env, enabled):
    monkeypatch.setattr(settings, "app_env", env)
    monkeypatch.setattr(settings, "temuflow_pending_enabled", enabled)
    with pytest.raises(HTTPException) as error:
        _read_configured_policy()
    assert error.value.status_code == 503
    assert error.value.detail == "TEMUFLOW_PENDING_DISABLED"


def test_route_does_not_create_pending_database():
    with pytest.raises(ValueError):
        _open_existing_store(Path("not-a-provisioned-store.sqlite3"))
