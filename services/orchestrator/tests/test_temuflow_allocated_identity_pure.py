import pytest
from pydantic import ValidationError

from src.sofort_orchestrator.domain.temuflow import TemuAllocatedIdentity, TemuflowDraft, operation_payload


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
