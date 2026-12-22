import json
from uuid import uuid4

import pytest
from pydantic import ValidationError

from src.sofort_orchestrator.application.temuflow_record_only import _record_only_request
from src.sofort_orchestrator.domain.temuflow import (
    TemuAllocatedIdentity, TemuflowDraft, operation_payload, record_only_delivery_contract,
)
from src.sofort_orchestrator.infra.temuflow_capability import (
    RECORD_ONLY_EVIDENCE_PATHS, CapabilityUnverified, RecordOnlyBinding, decode_record_only_evidence,
)
from src.sofort_orchestrator.infra.temuflow_client import TemuflowError, operation_request_fingerprint
from src.sofort_orchestrator.infra.temuflow_system_claim import SystemIntakeClaim


SOURCE = "4069943933444"
TARGET = "4069943933413"
ALLOCATION = "63ce41d9-7de1-4d89-abf1-f10ddb5460a6"
DRAFT = {
    "operation": "create", "title": "Chair",
    "fulfillment": {"handling_days": 3, "transit_min_days": 20, "transit_max_days": 30,
                    "handling_day_type": "business", "transit_day_type": "calendar",
                    "availability_type": "in_stock"},
}


def test_v16_variant_distinguishes_source_and_marketplace_identity():
    draft = TemuflowDraft.model_validate(DRAFT)
    a = TemuAllocatedIdentity(source_ean=SOURCE, temu_ean=TARGET, temu_allocation_id=ALLOCATION)
    common = dict(product_id="wh-stage:kid:2", revision=1, ean=SOURCE, availability=1)
    legacy, = operation_payload(draft, **common)["product"]["variants"]
    v16, = operation_payload(draft, **common, allocation=a)["product"]["variants"]
    assert legacy.pop("ean") == SOURCE
    assert v16.pop("source_ean") == SOURCE
    assert v16.pop("temu_ean") == TARGET
    assert v16.pop("temu_allocation_id") == ALLOCATION
    assert v16 == legacy


@pytest.mark.parametrize("changes", [
    {"temu_ean": SOURCE},
    {"temu_ean": "0" + SOURCE},
    {"temu_ean": TARGET[:-1] + "0"},
    {"temu_allocation_id": ALLOCATION.upper()},
    {"temu_allocation_id": "00000000-0000-0000-0000-000000000000"},
])
def test_invalid_allocation_cannot_form_v16_identity(changes):
    with pytest.raises(ValidationError):
        TemuAllocatedIdentity.model_validate({"source_ean": SOURCE, "temu_ean": TARGET,
                                              "temu_allocation_id": ALLOCATION} | changes)


def test_employee_draft_cannot_self_assert_allocation():
    with pytest.raises(ValidationError):
        TemuflowDraft.model_validate(DRAFT | {"temu_allocation_id": ALLOCATION})
    draft = TemuflowDraft.model_validate(DRAFT)
    a = TemuAllocatedIdentity(source_ean=SOURCE, temu_ean=TARGET, temu_allocation_id=ALLOCATION)
    with pytest.raises(ValueError):
        operation_payload(draft, product_id="wh-stage:kid:2", revision=1, ean=SOURCE, availability=0, allocation=a)


def test_v16_record_only_header_and_exact_capability():
    a = TemuAllocatedIdentity(source_ean=SOURCE, temu_ean=TARGET, temu_allocation_id=ALLOCATION)
    draft = TemuflowDraft.model_validate(DRAFT)
    product = "wh-stage:kid:2"
    body = operation_payload(draft, product_id=product, revision=1, ean=SOURCE, availability=1, allocation=a)
    assert record_only_delivery_contract(body) == "1.6.0"
    fp = operation_request_fingerprint(external_product_id=product, if_match=0, body=body, record_only=True)
    claim = SystemIntakeClaim(str(uuid4()), json.dumps(body).encode(), product, 1, fp,
                              record_only_request_id=str(uuid4()), contract_version="1.6.0")
    assert _record_only_request(claim, contract_version="1.6.0")[1]["X-WareHub-Contract-Version"] == "1.6.0"
    with pytest.raises(TemuflowError):
        _record_only_request(claim, contract_version="1.5.0")
    assert RECORD_ONLY_EVIDENCE_PATHS["1.6.0"] == "/capabilities/automatic-intake/evidence-v1-6/"
    payload = dict(contract_version="1.6.0", operation="create", client_id=1, source_id=2, seller_id=3,
                   policy_version=4, scopes=["products:read", "products:write"], ready=False, intake_ready=True,
                   target=None, evidence_id=None, blockers=["AUTOMATIC_PIPELINE_UNVERIFIED"])
    binding = RecordOnlyBinding(1, 2, 3, 4, True, "1.6.0")
    assert decode_record_only_evidence(payload, expected=binding).intake_ready
    with pytest.raises(CapabilityUnverified):
        decode_record_only_evidence(payload | {"contract_version": "1.5.0"}, expected=binding)
