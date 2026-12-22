import json
from uuid import uuid4

import pytest
from pydantic import ValidationError

from src.sofort_orchestrator.application.temuflow_record_only import _record_only_request
from src.sofort_orchestrator.domain.temuflow import TemuflowDraft, operation_payload, publication_status, stock_only_warehub_intake
from src.sofort_orchestrator.infra.temuflow_capability import (
    CapabilityUnverified, RecordOnlyBinding, decode_record_only_evidence,
)
from src.sofort_orchestrator.infra.temuflow_client import TemuflowError, operation_request_fingerprint
from src.sofort_orchestrator.infra.temuflow_system_claim import SystemIntakeClaim


DAYS = {"handling_days": 3, "transit_min_days": 20, "transit_max_days": 30}
LEGACY = {**DAYS, "day_type": "business"}
SPLIT = {**DAYS, "handling_day_type": "business", "transit_day_type": "calendar"}
PRODUCT = "wh-stage:kid:123"


def request(terms, *, stock_only=False):
    draft = TemuflowDraft.model_validate({"operation": "create", "title": "Chair", "fulfillment": terms})
    if stock_only:
        draft = stock_only_warehub_intake(draft)
    return operation_payload(draft, product_id=PRODUCT, revision=1, ean="4069943933444", availability=1)


@pytest.mark.parametrize(("terms", "version"), [(LEGACY, "1.4.0"), (SPLIT, "1.5.0")])
def test_record_only_delivery_header_and_original_day_types(terms, version):
    body = request(terms, stock_only=True)
    expected = {"market": "DE", **terms}
    if version == "1.5.0":
        expected["availability_type"] = "in_stock"
    assert body["product"]["fulfillment"] == expected
    assert publication_status({"payload": body["product"]})["fulfillment"] == body["product"]["fulfillment"]
    fingerprint = operation_request_fingerprint(external_product_id=PRODUCT, if_match=0, body=body, record_only=True)
    claim = SystemIntakeClaim(str(uuid4()), json.dumps(body).encode(), PRODUCT, 1, fingerprint,
                              record_only_request_id=str(uuid4()), contract_version=version)
    path, headers = _record_only_request(claim, contract_version=version)
    assert path == f"/products/{PRODUCT}/operations/"
    assert headers.get("X-WareHub-Contract-Version") == ("1.5.0" if terms is SPLIT else None)
    assert headers["X-WareHub-Record-Only"] == "true"
    assert headers["If-Match"] == '"0"'
    with pytest.raises(TemuflowError):
        _record_only_request(claim, contract_version="1.4.0" if version == "1.5.0" else "1.5.0")


@pytest.mark.parametrize("terms", [DAYS, DAYS | {"handling_day_type": "business"},
    DAYS | {"transit_day_type": "calendar"}, SPLIT | {"day_type": "business"},
    SPLIT | {"handling_day_type": "working"}, SPLIT | {"transit_day_type": None},
    SPLIT | {"transit_min_days": 31}, SPLIT | {"handling_days": True}])
def test_invalid_representation_is_not_serialized(terms):
    with pytest.raises(ValidationError):
        request(terms)


def test_legacy_capability_cannot_authorize_v15():
    payload = dict(contract_version="1.4.0", operation="create", client_id=1, source_id=2, seller_id=3,
                   policy_version=4, scopes=["products:read"], ready=False, intake_ready=False, target=None,
                   evidence_id=None, blockers=["AUTOMATIC_PIPELINE_UNVERIFIED"])
    assert not decode_record_only_evidence(payload, expected=RecordOnlyBinding(1, 2, 3, 4, True)).ready
    with pytest.raises(CapabilityUnverified):
        decode_record_only_evidence(payload, expected=RecordOnlyBinding(1, 2, 3, 4, True, "1.5.0"))


def test_transit_day_type_changes_provider_exact_fingerprint():
    args = dict(external_product_id=PRODUCT, if_match=0, record_only=True)
    split = operation_request_fingerprint(body=request(SPLIT), **args)
    assert split != operation_request_fingerprint(body=request(SPLIT | {"transit_day_type": "business"}), **args)


def test_stock_only_intake_freezes_availability_without_overwriting_actual_quantity():
    body = request(SPLIT, stock_only=True)
    assert body == request(SPLIT | {"availability_type": "in_stock"}, stock_only=True)
    assert body["product"]["fulfillment"]["availability_type"] == "in_stock"
    assert body["product"]["variants"][0]["available_quantity"] == 1
    assert "availability_type" not in request(LEGACY, stock_only=True)["product"]["fulfillment"]
    with pytest.raises(ValueError, match="made-to-order"):
        request(SPLIT | {"availability_type": "made_to_order"}, stock_only=True)
    with pytest.raises(ValidationError):
        request(SPLIT | {"availability_type": None}, stock_only=True)
    with pytest.raises(ValidationError):
        request(LEGACY | {"availability_type": "in_stock"}, stock_only=True)


def test_old_split_body_without_stock_type_cannot_be_released_as_v15():
    body = request(SPLIT)
    fingerprint = operation_request_fingerprint(external_product_id=PRODUCT, if_match=0, body=body, record_only=True)
    claim = SystemIntakeClaim(str(uuid4()), json.dumps(body).encode(), PRODUCT, 1, fingerprint,
                              record_only_request_id=str(uuid4()), contract_version="1.5.0")
    with pytest.raises(TemuflowError):
        _record_only_request(claim, contract_version="1.5.0")
