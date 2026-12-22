import pytest

from src.sofort_orchestrator.infra.settings import Settings
from src.sofort_orchestrator.infra.temuflow_client import RealStageTemuflowReadClient, TemuflowError


def make_client(**overrides):
    values = dict(enabled=True, app_env="stage", api_key="not-a-real-credential", timeout=1)
    return RealStageTemuflowReadClient(**(values | overrides))


def test_real_read_defaults_off_without_credential(monkeypatch):
    for name in ("APP_ENV", "TEMUFLOW_REAL_READ_ENABLED", "TEMUFLOW_REAL_READ_KEY"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings()
    assert settings.app_env == ""
    assert not settings.temuflow_real_read_enabled
    assert settings.temuflow_real_read_key == ""


@pytest.mark.parametrize("overrides", [
    {"enabled": False}, {"enabled": 1}, {"app_env": ""}, {"app_env": "prod"},
    {"api_key": ""}, {"api_key": "invalid\ncredential"}, {"timeout": float("inf")},
    {"timeout": 0},
])
def test_guard_rejects_unsafe_configuration(overrides):
    with pytest.raises(ValueError):
        make_client(**overrides)


def test_approved_origin_is_fixed_without_opening_a_connection():
    client = make_client()
    try:
        assert client.base == "https://temuflow.automatonsoft.de/api/external/v1"
        assert client.http._client is None
    finally:
        client.close()


@pytest.mark.parametrize("method,path,options,expected", [
    ("POST", "/products/wh-stage:kid:1/operations/", {}, "TEMUFLOW_REAL_READ_ONLY"),
    ("PATCH", "/products/wh-stage:kid:1/", {}, "TEMUFLOW_REAL_READ_ONLY"),
    ("DELETE", "/products/wh-stage:kid:1/", {}, "TEMUFLOW_REAL_READ_ONLY"),
    ("GET", "/products/wh-stage:kid:1/", {"payload": {}}, "TEMUFLOW_REAL_READ_ONLY"),
    ("GET", "/products/../", {}, "TEMUFLOW_REAL_READ_PATH_NOT_ALLOWED"),
    ("GET", "/products/%2e%2e/", {}, "TEMUFLOW_REAL_READ_PATH_NOT_ALLOWED"),
    ("GET", "//temuflow.automatonsoft.de/", {}, "TEMUFLOW_REAL_READ_PATH_NOT_ALLOWED"),
    ("GET", "/categories/?next=x", {}, "TEMUFLOW_REAL_READ_PATH_NOT_ALLOWED"),
])
def test_forbidden_request_is_rejected_before_transport(method, path, options, expected):
    client = make_client()
    try:
        with pytest.raises(TemuflowError) as failure:
            client._request(method, path, "test-request-id", **options)
        assert failure.value.code == expected
        assert client.http._client is None
    finally:
        client.close()


def test_public_submission_method_is_also_blocked():
    client = make_client()
    try:
        with pytest.raises(TemuflowError, match="TEMUFLOW_REAL_READ_ONLY"):
            client.submit("wh-stage:kid:1", "test-request-id", "test-key", 0, {"revision": 1})
        assert client.http._client is None
    finally:
        client.close()
