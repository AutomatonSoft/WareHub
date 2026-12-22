"""Local temporary SQLite only. No network, worker, provider or mocked integration."""
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from uuid import uuid4

import pytest

from src.sofort_orchestrator.infra.temuflow_canary_journal import CanaryIntakeJournal, CanaryLockedError, VerifiedIntakeGrant
from src.sofort_orchestrator.infra.temuflow_client import CommandKeyReadback, operation_request_fingerprint


ID = "wh-stage:kid:123"
EAN = "4069943933444"
KEY = "local-test-idempotency"
ITEM = {"operation": "create", "revision": 1, "product": {"product_id": ID, "variants": [{"ean": EAN}]}}
BODY = json.dumps(ITEM).encode()
FINGERPRINT = operation_request_fingerprint(external_product_id=ID, if_match=0, body=ITEM)


def new_grant():
    return VerifiedIntakeGrant(uuid4(), "approved-actor", "seller-01", 123, EAN, "verified-revision", ID,
                               0, FINGERPRINT, 200)


def configure(tmp_path):
    path = tmp_path / "isolated.sqlite"
    path.touch(mode=0o600)
    return path, CanaryIntakeJournal(path, enabled=True, app_env="stage")


def reserve(journal, grant, body=BODY, key=KEY):
    journal.prepare(grant, body=body, idempotency_key=key, now=100)


def claim(journal, grant, **changes):
    args = dict(grant_id=grant.grant_id, actor=grant.actor, verified_source_revision=grant.source_revision, now=101)
    return journal.start_once(**(args | changes))


def test_provisioning_is_explicit_and_rejects_unsafe_mode(tmp_path):
    path, journal = configure(tmp_path)
    with pytest.raises(ValueError):
        CanaryIntakeJournal(path, enabled=False, app_env="stage")
    with pytest.raises(ValueError):
        CanaryIntakeJournal(path, enabled=True, app_env="prod")
    with pytest.raises(sqlite3.OperationalError, match="no such table"):
        reserve(journal, new_grant())
    journal.initialize()
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM temuflow_intake_once").fetchone() == (0,)


def test_atomic_claim_and_restart_do_not_permit_second_attempt(tmp_path):
    path, journal = configure(tmp_path)
    journal.initialize()
    grant = new_grant()
    reserve(journal, grant)
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(claim, journal, grant) for _ in range(2)]
    outcomes = [future.exception() for future in futures]
    assert sum(outcome is None for outcome in outcomes) == 1
    assert sum(isinstance(outcome, CanaryLockedError) for outcome in outcomes) == 1
    attempt = next(future.result() for future in futures if future.exception() is None)
    assert attempt.body == BODY and attempt.idempotency_key == KEY
    assert KEY not in repr(attempt)
    reopened = CanaryIntakeJournal(path, enabled=True, app_env="stage")
    with pytest.raises(CanaryLockedError):
        reserve(reopened, replace(grant, grant_id=uuid4(), expires_at=220), key="new-item-attempt")
    with pytest.raises(CanaryLockedError):
        claim(reopened, grant)


def test_expired_stale_or_changed_request_remains_blocked(tmp_path):
    _, journal = configure(tmp_path)
    journal.initialize()
    grant = new_grant()
    with pytest.raises(ValueError):
        reserve(journal, grant, body=BODY.replace(b'"revision": 1', b'"revision": 2'))
    reserve(journal, grant)
    with pytest.raises(CanaryLockedError):
        claim(journal, grant, verified_source_revision="new-source-revision")
    with pytest.raises(CanaryLockedError):
        claim(journal, grant, actor="different-actor")
    with pytest.raises(CanaryLockedError):
        claim(journal, grant, now=200)


def test_unknown_and_exact_provider_accepted_both_lock_replay(tmp_path):
    path, journal = configure(tmp_path)
    journal.initialize()
    grant = new_grant()
    reserve(journal, grant)
    claim(journal, grant)
    journal.mark_unknown(grant.grant_id)
    command = uuid4()
    evidence = CommandKeyReadback(command, "ACCEPTED", FINGERPRINT)
    with pytest.raises(CanaryLockedError):
        journal.record_readback(grant.grant_id, lookup_key=KEY, readback=replace(evidence, request_fingerprint="f" * 64))
    with pytest.raises(CanaryLockedError):
        journal.record_readback(grant.grant_id, lookup_key="wrong-key", readback=evidence)
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT state FROM temuflow_intake_once").fetchone() == ("UNKNOWN",)
    journal.record_readback(grant.grant_id, lookup_key=KEY, readback=evidence)
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT state, command_id FROM temuflow_intake_once").fetchone() == ("ACCEPTED", str(command))
    with pytest.raises(CanaryLockedError):
        claim(journal, grant)
