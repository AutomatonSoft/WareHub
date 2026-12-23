"""Real local SQLite and pure contract checks. No network or marketplace fixtures."""
from concurrent.futures import ThreadPoolExecutor
from tempfile import mkdtemp
from pathlib import Path
import sqlite3

import pytest
from pydantic import ValidationError

from src.sofort_orchestrator.infra.temuflow_authoring_store import DraftConflict, load, provision, save, verify_provisioned
from src.sofort_orchestrator.api.temuflow_authoring_routes import DraftWrite


def draft():
    return dict(title="", description="unfinished", category_id="12345", gross="",
                vat="", country="", length="", width="", height="", weight="",
                variation_name="", variation_value="", handling="", min="", max="",
                handling_type="", transit_type="", photos=[], attribute_values={})


def test_real_sqlite_revisions_scope_and_concurrency():
    path = Path(mkdtemp(prefix="warehub-authoring-qa-")).resolve() / "drafts.sqlite3"
    provision(path)
    with pytest.raises(FileExistsError):
        provision(path)
    identity = ("qa-actor-one", 1, "4062292005305")
    assert load(path, identity) == (0, None)
    assert save(path, identity, 0, draft()) == 1
    assert load(path, identity) == (1, draft())
    for other in (("qa-actor-two", 1, identity[2]), (identity[0], 2, identity[2]), (identity[0], 1, "4062292005312")):
        assert load(path, other) == (0, None)
    def concurrent(title):
        try:
            return save(path, identity, 1, {**draft(), "title": title})
        except DraftConflict:
            return "conflict"
    with ThreadPoolExecutor(2) as executor:
        assert sorted(map(str, executor.map(concurrent, ("first", "second")))) == ["2", "conflict"]
    revision, value = load(path, identity)
    assert revision == 2 and value["title"] in ("first", "second")
    with pytest.raises(DraftConflict):
        save(path, identity, 1, {**draft(), "title": "stale"})
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM temu_authoring_draft").fetchone() == (2,)
    assert load(path, identity) == (revision, value)


def test_strict_incomplete_draft_not_intake_payload():
    request = dict(source_ean="4062292005305", expected_revision=0, draft=draft())
    model = DraftWrite.model_validate(request)
    assert model.draft.category_id == "12345" and not model.draft.title
    for change in ({"operation": "create"}, {"temu_ean": "4071489360394"}, {"title": "a" * 501},
                   {"photos": ["blob:local"]}, {"photos": ["https://user:pass@example.test/image"]},
                   {"attribute_values": {"not-category-id": "value"}}):
        with pytest.raises(ValidationError):
            DraftWrite.model_validate({**request, "draft": {**draft(), **change}})
    with pytest.raises(ValidationError):
        DraftWrite.model_validate({**request, "expected_revision": True})


def test_default_off_and_missing_auth_no_network(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.sofort_orchestrator.api.temuflow_authoring_routes import router, settings
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    path = "/api/v1/orchestrator/temuflow/4510/authoring-draft"
    monkeypatch.setattr(settings, "app_env", "stage")
    monkeypatch.setattr(settings, "service_auth_token", "qa-only-never-used")
    monkeypatch.delenv("TEMUFLOW_AUTHORING_DRAFT_ENABLED", raising=False)
    assert client.get(path).status_code == 503
    monkeypatch.setenv("TEMUFLOW_AUTHORING_DRAFT_ENABLED", "1")
    response = client.get(path)
    assert response.status_code == 401 and response.headers["cache-control"] == "no-store"
    response = client.put(path, json={"source_ean": "4062292005305", "expected_revision": 0, "draft": draft()})
    assert response.status_code == 401 and response.headers["cache-control"] == "no-store"

def test_provision_check_is_metadata_only():
    path = Path(mkdtemp(prefix="warehub-authoring-provision-qa-")).resolve() / "drafts.sqlite3"
    with pytest.raises(FileNotFoundError):
        verify_provisioned(path)
    provision(path)
    identity = ("qa", 1, "4062292005305")
    save(path, identity, 0, draft())
    previous = path.read_bytes()
    verify_provisioned(path)
    assert path.read_bytes() == previous
    assert load(path, identity) == (1, draft())
    path.chmod(0o640)
    with pytest.raises(ValueError):
        verify_provisioned(path)
    assert path.read_bytes() == previous
