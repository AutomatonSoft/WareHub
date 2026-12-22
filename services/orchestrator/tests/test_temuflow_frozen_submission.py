import json
import sqlite3

import pytest

from src.sofort_orchestrator.infra.temuflow_frozen_submission import FROZEN_SUBMISSION_SCHEMA, freeze_submission


EAN = "4069943933444"
SNAPSHOT = {"schema": "warehub-inventory-v1", "kid_id": 123, "eans": [EAN], "available_quantity": 0}
DRAFT = {
    "operation": "create", "title": "Étagère", "category_id": "5001",
    "images": ["https://images.example.invalid/example.webp"],
    "source_price": {"amount_minor": 7200, "vat_rate_bps": 1900},
    "fulfillment": {"handling_days": 3, "transit_min_days": 2, "transit_max_days": 5, "day_type": "business"},
}


@pytest.fixture
def conn():
    database = sqlite3.connect(":memory:")
    try:
        database.execute(FROZEN_SUBMISSION_SCHEMA)
        yield database
    finally:
        database.close()


def freeze(conn, **overrides):
    inputs = dict(enabled=True, app_env="stage", seller="JV", namespace="wh-stage", kid=123,
                  selected_ean=EAN, draft_input=DRAFT, trusted_inventory=SNAPSHOT,
                  submitted_by="employee-1", owner_policy_id="owner-policy")
    return freeze_submission(conn, **(inputs | overrides))


def test_exact_repeat_reuses_intent_and_changed_snapshot_has_new_revision(conn):
    first = freeze(conn)
    assert freeze(conn, selected_ean=EAN.zfill(14), draft_input=dict(reversed(list(DRAFT.items())))) == first
    changed = freeze(conn, trusted_inventory=SNAPSHOT | {"available_quantity": 12})
    assert (first.source_revision, changed.source_revision) == (1, 2)
    old = json.loads(first.request_body)
    new = json.loads(changed.request_body)
    assert old["revision"] == new["revision"] == 1  # Provider wire version is different.
    assert old["product"]["variants"][0]["available_quantity"] == 0
    assert new["product"]["variants"][0]["available_quantity"] == 12
    assert old["product"]["fulfillment"]["transit_max_days"] == 5
    assert old["product"]["variants"][0]["source_price"]["amount_minor"] == 7200
    assert first.request_fingerprint != changed.request_fingerprint
    assert freeze(conn) == first  # Do not re-arm an old intent, regardless of result.
    assert freeze(conn, seller="JV2").source_revision == 1


@pytest.mark.parametrize("field", ["fulfillment", "images", "source_price"])
def test_missing_explicit_publish_input_is_rejected(conn, field):
    with pytest.raises(ValueError):
        freeze(conn, draft_input=DRAFT | {field: None})
    assert conn.execute("SELECT COUNT(*) FROM temuflow_frozen_submission").fetchone() == (0,)


@pytest.mark.parametrize("overrides", [
    {"enabled": False}, {"app_env": "prod"}, {"selected_ean": "4070863215213"},
    {"trusted_inventory": SNAPSHOT | {"available_quantity": None}},
    {"trusted_inventory": SNAPSHOT | {"available_quantity": False}},
    {"trusted_inventory": SNAPSHOT | {"kid_id": True}},
])
def test_source_mismatch_and_unsafe_mode_fail_closed(conn, overrides):
    with pytest.raises(ValueError):
        freeze(conn, **overrides)


def test_internal_admission_partitions_authority_and_persists_first_audit(conn):
    from src.sofort_orchestrator.application.temuflow_pending_admission import PendingIntakePolicy, PendingIntakeAdmission

    audit = []
    admission = PendingIntakeAdmission(
        policy=PendingIntakePolicy("owner-policy", "JV", "wh-stage", app_env="stage", enabled=True),
        has_marketplace_permission=lambda subject, seller, kid: (subject, seller, kid) in {
            ("employee-1", "JV", 123), ("employee-2", "JV", 123),
        },
        read_authoritative_inventory=lambda kid: audit.append(kid) or SNAPSHOT,
    )
    args = dict(kid=123, selected_ean=EAN, draft_input=DRAFT)
    with pytest.raises(PermissionError):
        admission.admit(conn, verified_subject_id="denied", **args)
    assert audit == []
    first = admission.admit(conn, verified_subject_id="employee-1", **args)
    assert admission.admit(conn, verified_subject_id="employee-2", **args) == first
    assert conn.execute(
        "SELECT seller, namespace, submitted_by, owner_policy_id FROM temuflow_frozen_submission",
    ).fetchall() == [("JV", "wh-stage", "employee-1", "owner-policy")]


@pytest.mark.parametrize("env, enabled", [("stage", False), ("prod", True), ("", True)])
def test_internal_admission_disabled_before_entitlement_or_inventory(conn, env, enabled):
    from src.sofort_orchestrator.application.temuflow_pending_admission import PendingIntakePolicy, PendingIntakeAdmission

    def forbidden(*args):
        pytest.fail("No authority or inventory read while disabled")

    admission = PendingIntakeAdmission(
        policy=PendingIntakePolicy("owner-policy", "JV", "wh-stage", app_env=env, enabled=enabled),
        has_marketplace_permission=forbidden,
        read_authoritative_inventory=forbidden,
    )
    with pytest.raises(PermissionError):
        admission.admit(conn, verified_subject_id="employee-1", kid=123, selected_ean=EAN, draft_input=DRAFT)
