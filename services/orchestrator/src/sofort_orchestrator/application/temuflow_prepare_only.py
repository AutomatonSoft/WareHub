"""Explicit Stage-local preparation of the existing record-only ledger.

No API route, transport client, sender or provider request. Use only after a
verified employee's normal pending intake has frozen an allocated pilot.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import stat
import sys
from contextlib import closing
from pathlib import Path
from uuid import UUID

from ..infra.http_client import HttpClient
from ..infra.settings import settings
from ..infra.temuflow_journal_provision import JOURNAL, LOCK_NAME
from ..infra.temuflow_system_claim import SystemIntakeLedger, SystemIntakeLocked
from ..infra.temuflow_warehub_identity import recheck_jv_employee
from .temuflow_record_only_worker import PilotPin, verified_digest


def _uuid4(value):
    try:
        parsed = UUID(value)
        return str(parsed) == value and parsed.version == 4
    except (ValueError, TypeError, AttributeError):
        return False


def _prepare_frozen(db, *, policy, pin, inventory, actor_eligible):
    """Private operation; callers must hold the normal persistent worker lock."""
    if (actor_eligible is not True or policy.app_env != "stage" or policy.account != "JV"
            or policy.source != "warehub" or policy.enabled is not True or pin.contract_version != "1.6.0"):
        raise SystemIntakeLocked("Record-only prepare is unavailable")
    frozen = db.execute(
        """SELECT source_digest, frozen_source, request_body, submitted_by
           FROM temuflow_frozen_submission WHERE seller=? AND namespace=? AND kid=?
           AND source_revision=? AND owner_policy_id=? AND policy_source=?
           AND source_revision=(SELECT MAX(source_revision) FROM temuflow_frozen_submission
                                WHERE seller=? AND namespace=? AND kid=?)""",
        (policy.seller, policy.namespace, pin.kid, pin.local_source_revision,
         policy.policy_id, policy.source, policy.seller, policy.namespace, pin.kid),
    ).fetchone()
    if frozen is None:
        raise SystemIntakeLocked("No exact frozen allocated intent")
    digest = verified_digest(pin, policy, frozen, inventory)
    body_digest = hashlib.sha256(frozen[2]).hexdigest()
    ledger = SystemIntakeLedger(db, policy=policy, claim_enabled=True, record_only_enabled=True,
                                record_only_contract="1.6.0")

    # Validate the current immutable frozen record through the original ledger
    # boundary even when recovering a previously generated PREPARED receipt.
    ledger._eligible(pin.kid, pin.local_source_revision, digest)

    def receipt():
        return db.execute(
            """SELECT namespace,ean,source_revision,source_digest,policy_id,policy_source,
                      request_fingerprint,body_digest,idempotency_key,state,command_id,
                      record_only_request_id,record_only_status
                 FROM temuflow_system_intake WHERE seller=? AND kid=?""",
            (policy.seller, pin.kid),
        ).fetchone()

    if receipt() is None:
        ledger.prepare(kid=pin.kid, source_revision=pin.local_source_revision,
                       verified_current_digest=digest)
    row = receipt()
    expected = (policy.namespace, pin.ean.zfill(14), pin.local_source_revision, digest,
                policy.policy_id, policy.source, pin.provider_fingerprint, body_digest)
    if (row is None or row[:8] != expected or row[9] != "PREPARED"
            or row[10] is not None or row[12] is not None or row[8] == row[11]
            or not _uuid4(row[8]) or not _uuid4(row[11])):
        raise SystemIntakeLocked("Existing intake is not an exact unsent PREPARED receipt")
    return {"source_revision": pin.local_source_revision, "payload_sha256": body_digest,
            "idempotency_key_sha256": hashlib.sha256(row[8].encode("ascii")).hexdigest()}


def main():
    # No arbitrary KID, file path, inventory or draft input from arguments.
    if (len(sys.argv) != 1 or os.getenv("TEMUFLOW_RECORD_ONLY_PREPARE_ONLY_ENABLED") != "1"
            or settings.app_env != "stage" or os.getenv("TEMUFLOW_RECORD_ONLY_WORKER_ENABLED", "0") != "0"
            or os.getenv("TEMUFLOW_RECORD_ONLY_SEND_ENABLED", "0") != "0"
            or settings.temuflow_record_only_worker_enabled or settings.temuflow_record_only_send_enabled
            or settings.temuflow_mock_enabled or settings.temuflow_record_only_api_key
            or os.getenv("TEMUFLOW_RECORD_ONLY_API_KEY_FILE") or not settings.temuflow_jv_eligibility_token
            or Path(settings.temuflow_pending_store_path) != JOURNAL):
        raise SystemExit("Stage record-only prepare is disabled")
    from ..api.temuflow_pending_routes import _read_configured_policy, _open_existing_store, allocated_inventory

    lock = JOURNAL.parent / LOCK_NAME
    try:
        pin = PilotPin.load(settings.temuflow_record_only_pilot)
        policy = _read_configured_policy()
        if (pin.contract_version != "1.6.0" or str(pin.kid) != settings.temuflow_v16_kid_id
                or policy.source != "warehub"):
            raise SystemIntakeLocked("Wrong pinned intake")
        fd = os.open(lock, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or info.st_mode & 0o077 or info.st_nlink != 1):
                raise SystemIntakeLocked("Unsafe worker lock")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with closing(_open_existing_store(JOURNAL)) as db:
                http = HttpClient(4, 0)
                try:
                    inventory = allocated_inventory(http, pin.kid)  # GET only; no allocation
                finally:
                    http.close()
                eligible = recheck_jv_employee(pin.submitter_id,
                    api_token=settings.temuflow_jv_eligibility_token, app_env=settings.app_env)
                result = _prepare_frozen(db, policy=policy, pin=pin, inventory=inventory,
                                         actor_eligible=eligible)
            print(json.dumps(result, separators=(",", ":")))
        finally:
            os.close(fd)
    except Exception:
        # No raw errors: protected upstream data, raw keys and bodies stay private.
        raise SystemExit("Stage record-only prepare unavailable; inspect exact journal state before retry") from None


if __name__ == "__main__":
    main()
