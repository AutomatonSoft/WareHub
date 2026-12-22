import json
from uuid import uuid4

import pytest
from pydantic import ValidationError

from src.sofort_orchestrator.application.temuflow_record_only import _record_only_request
from src.sofort_orchestrator.domain.temuflow import TemuflowDraft, operation_payload, publication_status
from src.sofort_orchestrator.infra.temuflow_capability import (
    CapabilityUnverified, RecordOnlyBinding, decode_record_only_evidence,
)
from src.sofort_orchestrator.infra.temuflow_client import TemuflowError, operation_request_fingerprint
from src.sofort_orchestrator.infra.temuflow_system_claim import SystemIntakeClaim


DAYS = {"handling_days": 3, "transit_min_days": 20, "transit_max_days": 30}
LEGACY = {**DAYS, "day_type": "business"}
SPLIT = {**DAYS, "handling_day_type": "business", "transit_day_type": "calendar"}
PRODUCT = "wh-stage:kid:123"


def request(terms):
    draft = TemuflowDraft.model_validate({"operation": "create", "title": "Chair", "fulfillment": terms})
    return operation_payload(draft, product_id=PRODUCT, revision=1, ean="4069943933444", availability=1)


@pytest.mark.parametrize(("terms", "version"), [(LEGACY, "1.4.0"), (SPLIT, "1.5.0")])
def test_record_only_delivery_header_and_original_day_types(terms, version):
    body = request(terms)
    assert body["product"]["fulfillment"] == {"market": "DE", **terms}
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
