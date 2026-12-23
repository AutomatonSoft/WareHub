"""Real isolated SQLite using existing V1.6 contract fixtures; no provider calls."""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from dataclasses import replace
from uuid import uuid4

import pytest

from src.sofort_orchestrator.application.temuflow_pending_admission import PendingIntakePolicy
from src.sofort_orchestrator.application.temuflow_prepare_only import _prepare_frozen
from src.sofort_orchestrator.application.temuflow_record_only_worker import PilotPin
from src.sofort_orchestrator.infra.temuflow_client import operation_request_fingerprint
from src.sofort_orchestrator.infra.temuflow_frozen_submission import FROZEN_SUBMISSION_SCHEMA, freeze_submission
from src.sofort_orchestrator.infra.temuflow_system_claim import SYSTEM_CLAIM_SCHEMA, SystemIntakeLedger, SystemIntakeLocked
from test_temuflow_allocated_identity_pure import SOURCE, TARGET, ALLOCATION, DRAFT as V16_DRAFT
from test_temuflow_frozen_submission import DRAFT as FROZEN_DRAFT

POLICY = PendingIntakePolicy("policy", "seller-jv", "warehub", "wh-stage", "JV", "stage", True)
INVENTORY = {"schema": "warehub-temu-inventory-v2", "kid_id": 2, "account": "JV",
             "eans": [SOURCE, TARGET], "available_quantity": 1,
             "allocation": {"source_ean": SOURCE, "temu_ean": TARGET,
                            "temu_allocation_id": ALLOCATION}}


@pytest.fixture
def prepared_input():
    with sqlite3.connect(":memory:") as db:
        db.execute(FROZEN_SUBMISSION_SCHEMA)
        db.execute(SYSTEM_CLAIM_SCHEMA)
        actor = str(uuid4())
        intent = freeze_submission(db, enabled=True, app_env="stage", seller=POLICY.seller,
            namespace=POLICY.namespace, kid=2, selected_ean=SOURCE,
            draft_input=FROZEN_DRAFT | V16_DRAFT, trusted_inventory=INVENTORY,
            submitted_by=actor, owner_policy_id=POLICY.policy_id, policy_source=POLICY.source)
        body = json.loads(intent.request_body)
        pin = PilotPin(2, intent.source_revision, TARGET, body["product"]["category_id"],
            intent.source_digest, operation_request_fingerprint(
                external_product_id=body["product"]["product_id"], if_match=0, body=body,
                record_only=True), actor, 1, 2, 3, 4, "1.6.0", SOURCE, ALLOCATION, 1)
        yield db, pin, intent


def prepare(pair, **overrides):
    db, pin, _ = pair
    return _prepare_frozen(db, **({"policy": POLICY, "pin": pin, "inventory": INVENTORY,
                                  "actor_eligible": True} | overrides))


def test_existing_ledger_prepare_produces_only_hashes_and_exact_readback(prepared_input):
    db, pin, intent = prepared_input
    result = prepare(prepared_input)
    row = db.execute("SELECT idempotency_key,record_only_request_id,state,command_id FROM temuflow_system_intake").fetchone()
    assert result == {"source_revision": pin.local_source_revision,
                      "payload_sha256": hashlib.sha256(intent.request_body).hexdigest(),
                      "idempotency_key_sha256": hashlib.sha256(row[0].encode("ascii")).hexdigest()}
    assert row[0] != row[1] and row[2:] == ("PREPARED", None)
    assert row[0] not in json.dumps(result) and row[1] not in json.dumps(result)
    assert prepare(prepared_input) == result  # exact readback, no new key or row
    assert db.execute("SELECT count(*) FROM temuflow_system_intake").fetchone() == (1,)
    assert db.execute("SELECT idempotency_key,state FROM temuflow_system_intake").fetchone() == (row[0], "PREPARED")


def test_send_claim_cannot_be_reprepared(prepared_input):
    db, pin, _ = prepared_input
    prepare(prepared_input)
    ledger = SystemIntakeLedger(db, policy=POLICY, claim_enabled=True, record_only_enabled=True,
                                record_only_contract="1.6.0")
    claim = ledger.start_once(kid=pin.kid, source_revision=pin.local_source_revision,
                             verified_current_digest=pin.source_digest, require_record_only=True)
    before = db.execute("SELECT idempotency_key,state FROM temuflow_system_intake").fetchone()
    assert before == (claim.idempotency_key, "SEND_STARTED")
    with pytest.raises(SystemIntakeLocked):
        prepare(prepared_input)
    assert db.execute("SELECT idempotency_key,state FROM temuflow_system_intake").fetchone() == before


def test_actor_policy_stock_allocation_and_payload_drift_fail_closed(prepared_input):
    db, pin, _ = prepared_input
    for change in ({"actor_eligible": False},
                   {"policy": replace(POLICY, app_env="prod")},
                   {"policy": replace(POLICY, enabled=False)},
                   {"inventory": INVENTORY | {"available_quantity": 0}},
                   {"inventory": INVENTORY | {"allocation": INVENTORY["allocation"] | {
                       "temu_allocation_id": str(uuid4())}}},
                   {"pin": replace(pin, source_digest="0" * 64)},
                   {"pin": replace(pin, local_source_revision=2)}):
        with pytest.raises((ValueError, SystemIntakeLocked)):
            prepare(prepared_input, **change)
        assert db.execute("SELECT count(*) FROM temuflow_system_intake").fetchone() == (0,)


def test_changed_prepared_receipt_cannot_be_reused(prepared_input):
    db, _, _ = prepared_input
    prepare(prepared_input)
    with db:
        db.execute("UPDATE temuflow_system_intake SET body_digest=?", ("0" * 64,))
    with pytest.raises(SystemIntakeLocked):
        prepare(prepared_input)
    assert db.execute("SELECT count(*) FROM temuflow_system_intake").fetchone() == (1,)


def test_command_default_off_no_arguments():
    result = subprocess.run([sys.executable, "-m",
        "src.sofort_orchestrator.application.temuflow_prepare_only"],
        env={"PATH": os.environ.get("PATH", ""), "APP_ENV": "stage",
             "PYTHONDONTWRITEBYTECODE": "1"}, capture_output=True, text=True)
    assert result.returncode != 0 and not result.stdout
    assert "Stage record-only prepare is disabled" in result.stderr
