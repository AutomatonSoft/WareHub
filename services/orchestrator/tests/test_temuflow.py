from __future__ import annotations

import asyncio
import json
from contextlib import suppress
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from src.sofort_orchestrator.api.routes import Deps, settings
from src.sofort_orchestrator.application.job_worker import run_job_worker
from src.sofort_orchestrator.application.orchestrator_service import OrchestratorService
from src.sofort_orchestrator.application.temuflow_service import TemuflowService
from src.sofort_orchestrator.domain.temuflow import TemuflowDraft, operation_payload, publication_status
from src.sofort_orchestrator.infra.http_client import HttpClient
from src.sofort_orchestrator.infra.job_store import SqliteJobStore
from src.sofort_orchestrator.infra.temuflow_client import TemuflowClient, TemuflowError
from src.sofort_orchestrator.main import app


ACTOR = {"X-WareHub-Actor-Login": "operator"}
EAN = "4069943933444"
PRODUCT_ID = "wh-mock:kid:900001"
ROUTE = "/api/v1/orchestrator/temuflow/900001"


def test_warehub_can_only_target_loopback():
    http = HttpClient(1, 0)
    for origin in ("https://temu.example.invalid", "https://127.0.0.1@remote.invalid", "http://localhost:8091", "http://127.0.0.1:8091/path"):
        with pytest.raises(ValueError):
            TemuflowClient(http, origin=origin, api_key="mock-key", timeout=1)


def test_payload_does_not_invent_price_availability_or_brand_and_preserves_stock():
    draft = TemuflowDraft(
        operation="create", title="Test item", description="Plain text", images=["https://images.example.invalid/item.jpg"],
        source_price={"amount_minor": 259999, "vat_rate_bps": 1900},
        fulfillment={"handling_days": 5, "transit_min_days": 2, "transit_max_days": 4, "day_type": "business"},
    )
    request = operation_payload(draft, product_id=PRODUCT_ID, revision=1, ean=EAN, availability=None)
    product = request["product"]
    assert product["product_id"] == PRODUCT_ID
    assert product["description"] == {"format": "text", "value": "Plain text"}
    assert product["images"][0]["role"] == "main"
    assert product["fulfillment"]["handling_days"] == 5
    assert "brand" not in product and "manufacturer" not in product
    assert product["variants"][0] == {
        "variant_id": f"{PRODUCT_ID}:v1", "seller_sku": f"{PRODUCT_ID}:v1", "ean": EAN,
        "available_quantity": None,
        "source_price": {"amount_minor": 259999, "vat_rate_bps": 1900, "currency": "EUR", "type": "retail", "tax_basis": "gross"},
    }
    for count in (250, 0, None):
        stock = operation_payload(TemuflowDraft(operation="set_stock"), product_id=PRODUCT_ID, revision=2, ean="", availability=count)
        assert stock["available_quantity"] == count


@pytest.mark.parametrize(("publication", "expected"), [
    ({"preparation": {"state": "NOT_PREPARED"}}, "not_prepared"),
    ({"preparation": {"state": "BLOCKED", "blockers": ["STOCK_UNKNOWN@product.variants[0]"]}}, "blocked"),
    ({"create_readback": "MOCK_VERIFIED"}, "mock_only"),
    ({"temu_request": "MOCK_ONLY"}, "mock_only"),
    ({"mock": True}, "mock_only"),
    ({"storefront": "ACTIVE_REPORTED", "buyer_visibility": "NOT_PROVEN"}, "unknown"),
    ({"temu_request": "UNKNOWN"}, "manual_review"),
    ({"temu_request": "NEW_STATUS"}, "unknown"),
])
def test_polling_uses_publication_facts_never_command_acceptance(publication, expected):
    status = publication_status({"listing_state": "live", "publication": publication})
    assert status["state"] == expected


def test_job_queue_and_temuflow_contract_in_mock(tmp_path, monkeypatch):
    commands = {}
    writes = []
    product = None
    drop_response = True

    def send(request: httpx.Request):
        nonlocal product, drop_response
        if request.url.host == "inventory.test":
            assert request.method == "GET"
            return httpx.Response(200, json={
                "kid_id": 900001, "eans": [EAN], "recorded_quantity": 1, "available_quantity": None,
            })
        assert request.url.host == "127.0.0.1"
        assert request.headers["Authorization"] == "Bearer mock-key"
        assert request.headers["X-Request-Id"]
        if request.url.path.endswith("/categories/"):
            return httpx.Response(200, json={"categories": [], "tree": "UNAVAILABLE"})
        assert request.url.path.startswith(f"/api/external/v1/products/{PRODUCT_ID}/")
        if request.method == "GET":
            return httpx.Response(200, json=product) if product else httpx.Response(404, json={"error": "PRODUCT_NOT_FOUND"})
        body = json.loads(request.content)
        key = request.headers["Idempotency-Key"]
        if key in commands:
            old_body, old_match, response = commands[key]
            assert body == old_body and request.headers["If-Match"] == old_match
            return httpx.Response(202, json=response, headers={"Idempotent-Replayed": "true"})
        revision = body["revision"]
        match = request.headers["If-Match"]
        assert match == f'"{revision - 1}"'
        writes.append(body)
        response = {"command_id": str(uuid4()), "version": revision, "revision": revision, "external_product_id": PRODUCT_ID}
        commands[key] = (body, match, response)
        product = {**response, "listing_state": "unknown", "publication": {"preparation": {"state": "NOT_PREPARED"}}}
        if drop_response:
            drop_response = False
            raise httpx.ReadTimeout("mock lost response", request=request)
        return httpx.Response(202, json=response)

    http = HttpClient(1, 0)
    with httpx.Client(transport=httpx.MockTransport(send)) as client:
        monkeypatch.setattr(http, "_client", client)
        temuflow = TemuflowService(
            client=TemuflowClient(http, origin="http://127.0.0.1:8091", api_key="mock-key", timeout=1),
            http=http, database_url="http://inventory.test", database_token="mock-inventory", namespace="wh-mock",
        )
        store = SqliteJobStore(str(tmp_path / "jobs.sqlite3"))
        service = OrchestratorService(adapters=None, temuflow=temuflow)
        monkeypatch.setattr(Deps, "service", service)
        monkeypatch.setattr(Deps, "job_store", store)
        monkeypatch.setattr(settings, "enable_job_worker", True)
        api = TestClient(app)
        assert api.get(ROUTE).status_code == 401
        assert api.get(ROUTE, headers=ACTOR).json()["publication"]["state"] == "not_submitted"
        assert api.get("/api/v1/orchestrator/temuflow/categories", headers=ACTOR).json()["tree"] == "UNAVAILABLE"

        async def process(job_id):
            worker = asyncio.create_task(run_job_worker(service=service, job_store=store, poll_interval_seconds=0.01))
            try:
                async with asyncio.timeout(3):
                    while store.get_job(job_id=job_id).result is None:
                        await asyncio.sleep(0.01)
            finally:
                worker.cancel()
                with suppress(asyncio.CancelledError):
                    await worker

        jobs = [
            {"ean": EAN, "draft": {"operation": "create", "title": "Test"}},
            {"draft": {"operation": "update", "description": None}},
            {"draft": {"operation": "set_source_price", "source_price": {"amount_minor": 999, "vat_rate_bps": 1900}}},
            {"draft": {"operation": "set_stock"}},
        ]
        for item in jobs:
            request = {"submission_id": str(uuid4()), **item}
            queued = api.post(f"{ROUTE}/jobs", json=request, headers=ACTOR)
            assert queued.status_code == 202, queued.text
            job_id = queued.json()["job_id"]
            assert api.post(f"{ROUTE}/jobs", json=request, headers=ACTOR).json()["job_id"] == job_id
            assert api.post(f"{ROUTE}/jobs", json={**request, "ean": "4006381333931"}, headers=ACTOR).status_code == 409
            asyncio.run(process(job_id))
            job = store.get_job(job_id=job_id)
            assert job.result.results[0].data["publication_state"] == "accepted_not_published"
            assert job.result.results[0].data["command_id"]

        assert [item["revision"] for item in writes] == [1, 2, 3, 4]
        assert writes[1]["changes"] == {"description": None}
        assert writes[3]["available_quantity"] is None
        for operation in ("unpublish", "reactivate", "delete"):
            assert api.post(f"{ROUTE}/jobs", json={"submission_id": str(uuid4()), "draft": {"operation": operation}}, headers=ACTOR).status_code == 422
        assert api.get(ROUTE, headers=ACTOR).json()["publication"]["state"] == "not_prepared"
        product["publication"] = {"mock": True, "temu_request": "MOCK_ONLY", "create_readback": "MOCK_VERIFIED"}
        assert api.get(ROUTE, headers=ACTOR).json()["publication"]["state"] == "mock_only"


def test_conflict_does_not_rebase_or_repeat():
    def send(request):
        assert request.headers["If-Match"] == '"1"'
        return httpx.Response(412, json={"error": "VERSION_CONFLICT", "current_version": 2})

    http = HttpClient(1, 0)
    with httpx.Client(transport=httpx.MockTransport(send)) as transport:
        http._client = transport
        client = TemuflowClient(http, origin="http://127.0.0.1:8091", api_key="mock-key", timeout=1)
        with pytest.raises(TemuflowError, match="VERSION_CONFLICT") as result:
            client.submit(PRODUCT_ID, "request-test", "logical-test", 1, {"revision": 2})
        assert result.value.status == 412
