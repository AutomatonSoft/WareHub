import sqlite3
from dataclasses import replace
from uuid import uuid4

import pytest

from src.sofort_orchestrator.application.temuflow_pending_admission import PendingIntakePolicy
from src.sofort_orchestrator.infra.temuflow_client import CommandKeyReadback
from src.sofort_orchestrator.infra.temuflow_frozen_submission import FROZEN_SUBMISSION_SCHEMA, freeze_submission
from src.sofort_orchestrator.infra.temuflow_system_claim import SYSTEM_CLAIM_SCHEMA, SystemIntakeLedger, SystemIntakeLocked
from test_temuflow_frozen_submission import DRAFT, EAN, SNAPSHOT


POLICY = PendingIntakePolicy("policy", "seller-jv", "warehub", "wh-stage", "JV", "stage", True)


@pytest.fixture
def store():
    db = sqlite3.connect(":memory:")
    try:
        db.execute(FROZEN_SUBMISSION_SCHEMA)
        db.execute(SYSTEM_CLAIM_SCHEMA)
        yield db
    finally:
        db.close()


def freeze(store, quantity=0):
    return freeze_submission(
        store, enabled=True, app_env="stage", seller=POLICY.seller, namespace=POLICY.namespace,
        kid=123, selected_ean=EAN, draft_input=DRAFT, trusted_inventory=SNAPSHOT | {"available_quantity": quantity},
        submitted_by="employee-id", owner_policy_id=POLICY.policy_id, policy_source=POLICY.source,
    )


def identity(intent):
    return dict(kid=123, source_revision=intent.source_revision, verified_current_digest=intent.source_digest)


def test_claim_default_off_and_policy_source_must_match(store):
    intent = freeze(store)
    with pytest.raises(SystemIntakeLocked):
        SystemIntakeLedger(store, policy=POLICY).prepare(**identity(intent))
    changed = replace(POLICY, source="other")
    with pytest.raises(SystemIntakeLocked):
        SystemIntakeLedger(store, policy=changed, claim_enabled=True).prepare(**identity(intent))
    assert store.execute("SELECT COUNT(*) FROM temuflow_system_intake").fetchone() == (0,)


def test_prepared_key_persists_before_claim_and_unknown_never_rearms(store):
    intent = freeze(store)
    ledger = SystemIntakeLedger(store, policy=POLICY, claim_enabled=True)
    ledger.prepare(**identity(intent))
    key, status = store.execute("SELECT idempotency_key, state FROM temuflow_system_intake").fetchone()
    assert status == "PREPARED"
    attempt = ledger.start_once(**identity(intent))
    assert attempt.idempotency_key == key and attempt.request_body == intent.request_body
    with pytest.raises(SystemIntakeLocked):
        ledger.start_once(**identity(intent))
    ledger.reconcile(kid=123, lookup_key=key, readback=None)
    assert store.execute("SELECT state FROM temuflow_system_intake").fetchone() == ("UNKNOWN",)
    newer = freeze(store, quantity=12)
    with pytest.raises(SystemIntakeLocked):
        ledger.prepare(**identity(newer))
    with pytest.raises(SystemIntakeLocked):
        ledger.start_once(**identity(newer))
    with pytest.raises(SystemIntakeLocked):
        ledger.start_once(**identity(intent))


def test_source_drift_prevents_single_claim(store):
    old = freeze(store)
    ledger = SystemIntakeLedger(store, policy=POLICY, claim_enabled=True)
    ledger.prepare(**identity(old))
    with pytest.raises(SystemIntakeLocked):
        ledger.start_once(**(identity(old) | {"verified_current_digest": "0" * 64}))
    newer = freeze(store, quantity=12)
    with pytest.raises(SystemIntakeLocked):
        ledger.start_once(**identity(old))
    assert store.execute("SELECT state FROM temuflow_system_intake").fetchone() == ("PREPARED",)
    with pytest.raises(SystemIntakeLocked):
        ledger.prepare(**identity(newer))


def test_only_matching_readback_can_record_acceptance_without_replay(store):
    intent = freeze(store)
    ledger = SystemIntakeLedger(store, policy=POLICY, claim_enabled=True)
    ledger.prepare(**identity(intent))
    attempt = ledger.start_once(**identity(intent))
    proof = CommandKeyReadback(uuid4(), "ACCEPTED", attempt.request_fingerprint)
    with pytest.raises(SystemIntakeLocked):
        ledger.reconcile(kid=123, lookup_key=attempt.idempotency_key, readback=replace(proof, request_fingerprint="e" * 64))
    with pytest.raises(SystemIntakeLocked):
        ledger.reconcile(kid=123, lookup_key="other-key", readback=proof)
    assert store.execute("SELECT state FROM temuflow_system_intake").fetchone() == ("SEND_STARTED",)
    SystemIntakeLedger(store, policy=replace(POLICY, enabled=False)).reconcile(
        kid=123, lookup_key=attempt.idempotency_key, readback=proof,
    )
    assert store.execute("SELECT state FROM temuflow_system_intake").fetchone() == ("ACCEPTED",)
    with pytest.raises(SystemIntakeLocked):
        ledger.start_once(**identity(intent))
