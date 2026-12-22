"""Local automatic intake claim state only. No sender, scheduler, or route."""
from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
from dataclasses import dataclass, field
from uuid import uuid4

from ..application.temuflow_pending_admission import PendingIntakePolicy
from ..domain.temuflow import record_only_delivery_contract, product_identity, valid_gtin
from .temuflow_client import CommandKeyReadback, operation_request_fingerprint


SYSTEM_CLAIM_SCHEMA = """
CREATE TABLE temuflow_system_intake (
    seller TEXT NOT NULL,
    namespace TEXT NOT NULL,
    kid INTEGER NOT NULL,
    ean TEXT NOT NULL,
    source_revision INTEGER NOT NULL,
    source_digest TEXT NOT NULL,
    policy_id TEXT NOT NULL,
    policy_source TEXT NOT NULL,
    request_fingerprint TEXT NOT NULL,
    body_digest TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    state TEXT NOT NULL CHECK (state IN ('PREPARED', 'SEND_STARTED', 'UNKNOWN', 'ACCEPTED', 'REJECTED')),
    command_id TEXT UNIQUE,
    record_only_request_id TEXT UNIQUE,
    record_only_status TEXT,
    PRIMARY KEY (seller, kid),
    UNIQUE (seller, ean)
)
"""


class SystemIntakeLocked(RuntimeError):
    pass


@dataclass(frozen=True)
class SystemIntakeClaim:
    idempotency_key: str = field(repr=False)
    request_body: bytes = field(repr=False)
    external_product_id: str
    source_revision: int
    request_fingerprint: str
    if_match: int = 0
    record_only_request_id: str | None = field(default=None, repr=False)
    contract_version: str = "1.4.0"


class SystemIntakeLedger:
    """Uses the exact same pre-provisioned private store as the frozen snapshot."""
    def __init__(self, connection: sqlite3.Connection, *, policy: PendingIntakePolicy, claim_enabled: bool = False,
                 record_only_enabled: bool = False, record_only_contract: str = "1.4.0"):
        self._db = connection
        self._policy = policy
        self._claim_enabled = claim_enabled
        self._record_only_enabled = record_only_enabled is True
        self._record_only_contract = record_only_contract

    def _begin(self, *, claim: bool = True) -> None:
        if (self._policy.app_env != "stage" or self._policy.account != "JV"
                or (claim and (self._claim_enabled is not True or self._policy.enabled is not True))):
            raise SystemIntakeLocked("System intake claim is disabled")
        if self._db.in_transaction:
            raise SystemIntakeLocked("System claim owns its SQLite transaction")
        self._db.execute("BEGIN IMMEDIATE")

    def _eligible(self, kid: int, revision: int, verified_current_digest: str):
        """Digest must be recomputed with trusted source, not accepted from an HTTP caller."""
        p = self._policy
        if type(kid) is not int or kid <= 0 or type(revision) is not int or revision <= 0:
            raise SystemIntakeLocked("Invalid frozen intent identity")
        row = self._db.execute(
            """SELECT source_digest, frozen_source, request_body, request_fingerprint
               FROM temuflow_frozen_submission WHERE seller=? AND namespace=? AND kid=?
               AND source_revision=? AND owner_policy_id=? AND policy_source=?
               AND source_revision=(SELECT MAX(source_revision) FROM temuflow_frozen_submission
                                     WHERE seller=? AND namespace=? AND kid=?)""",
            (p.seller, p.namespace, kid, revision, p.policy_id, p.source, p.seller, p.namespace, kid),
        ).fetchone()
        if row is None or not isinstance(verified_current_digest, str):
            raise SystemIntakeLocked("No matching current source and owner policy")
        digest, frozen_bytes, body, fingerprint = row
        if digest != verified_current_digest or hashlib.sha256(frozen_bytes).hexdigest() != digest:
            raise SystemIntakeLocked("Current source does not match the frozen intent")
        try:
            frozen = json.loads(frozen_bytes)
            request = json.loads(body)
            external_id = product_identity(p.namespace, kid)
            variant, = request["product"]["variants"]
            wire_contract = record_only_delivery_contract(request) if self._record_only_enabled else "1.4.0"
            ean = variant["temu_ean" if wire_contract == "1.6.0" else "ean"]
            if (
                frozen["inventory"]["account"] != p.account or frozen["inventory"]["kid_id"] != kid
                or frozen["seller"] != p.seller or frozen["source"] != p.source or frozen["namespace"] != p.namespace
                or frozen["request"] != request or request["operation"] != "create" or request["revision"] != 1
                or (self._record_only_enabled and (
                    wire_contract != self._record_only_contract
                    or frozen.get("contract_version", "1.4.0") != self._record_only_contract
                ))
                or request["product"]["product_id"] != external_id or len(request["product"]["variants"]) != 1
                or not isinstance(ean, str) or not valid_gtin(ean)
                or operation_request_fingerprint(external_product_id=external_id, if_match=0, body=request) != fingerprint
            ):
                raise SystemIntakeLocked("Frozen request no longer matches the intake binding")
        except (ValueError, TypeError, AttributeError, KeyError, IndexError):
            raise SystemIntakeLocked("Frozen intake request is invalid") from None
        return digest, body, fingerprint, external_id, ean.zfill(14)

    def prepare(self, *, kid: int, source_revision: int, verified_current_digest: str) -> None:
        p = self._policy
        if self._db.in_transaction:
            raise SystemIntakeLocked("System claim owns its SQLite transaction")
        try:
            with self._db:
                self._begin()
                digest, body, fingerprint, external_id, ean = self._eligible(kid, source_revision, verified_current_digest)
                if self._record_only_enabled:
                    fingerprint = operation_request_fingerprint(
                        external_product_id=external_id, if_match=0, body=json.loads(body), record_only=True,
                    )
                self._db.execute(
                    """INSERT INTO temuflow_system_intake VALUES
                       (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PREPARED', NULL, ?, NULL)""",
                    (p.seller, p.namespace, kid, ean, source_revision, digest, p.policy_id, p.source, fingerprint,
                     hashlib.sha256(body).hexdigest(), str(uuid4()),
                     str(uuid4()) if self._record_only_enabled else None),
                )
        except sqlite3.IntegrityError:
            raise SystemIntakeLocked("Seller product intake is already locked") from None

    def start_once(self, *, kid: int, source_revision: int, verified_current_digest: str,
                   require_record_only: bool = False) -> SystemIntakeClaim:
        if require_record_only is True and not self._record_only_enabled:
            raise SystemIntakeLocked("Pending 1.4 record-only intake is not configured")
        p = self._policy
        if self._db.in_transaction:
            raise SystemIntakeLocked("System claim owns its SQLite transaction")
        with self._db:
            self._begin()
            digest, body, fingerprint, external_id, ean = self._eligible(kid, source_revision, verified_current_digest)
            if self._record_only_enabled:
                fingerprint = operation_request_fingerprint(
                    external_product_id=external_id, if_match=0, body=json.loads(body), record_only=True,
                )
            row = self._db.execute(
                """SELECT idempotency_key, record_only_request_id FROM temuflow_system_intake WHERE seller=? AND namespace=?
                   AND kid=? AND ean=? AND source_revision=? AND source_digest=? AND policy_id=?
                   AND policy_source=? AND request_fingerprint=? AND body_digest=? AND state='PREPARED'""",
                (p.seller, p.namespace, kid, ean, source_revision, digest, p.policy_id, p.source, fingerprint,
                 hashlib.sha256(body).hexdigest()),
            ).fetchone()
            if row is None or (row[1] is not None) != self._record_only_enabled:
                raise SystemIntakeLocked("Pending intake is missing or already claimed")
            changed = self._db.execute(
                """UPDATE temuflow_system_intake SET state='SEND_STARTED'
                   WHERE seller=? AND kid=? AND idempotency_key=? AND state='PREPARED'""",
                (p.seller, kid, row[0]),
            )
            if changed.rowcount != 1:
                raise SystemIntakeLocked("Pending intake is already claimed")
            attempt = SystemIntakeClaim(row[0], body, external_id, source_revision, fingerprint,
                                        record_only_request_id=row[1], contract_version=self._record_only_contract)
        return attempt

    def reconcile(self, *, kid: int, lookup_key: str, readback: CommandKeyReadback | None) -> None:
        """None is unknown; valid evidence never re-arms or releases the lock."""
        p = self._policy
        if self._db.in_transaction:
            raise SystemIntakeLocked("System claim owns its SQLite transaction")
        with self._db:
            self._begin(claim=False)
            row = self._db.execute(
                """SELECT idempotency_key, request_fingerprint, command_id FROM temuflow_system_intake
                   WHERE seller=? AND namespace=? AND kid=? AND policy_id=? AND policy_source=?
                   AND state IN ('SEND_STARTED', 'UNKNOWN')""",
                (p.seller, p.namespace, kid, p.policy_id, p.source),
            ).fetchone()
            if row is None or not isinstance(lookup_key, str) or not hmac.compare_digest(row[0], lookup_key):
                raise SystemIntakeLocked("No corresponding claimed intake")
            if readback is None:
                self._db.execute(
                    "UPDATE temuflow_system_intake SET state='UNKNOWN' WHERE idempotency_key=?", (lookup_key,),
                )
                return
            command_id = str(readback.command_id)
            if row[2] not in (None, command_id) or not hmac.compare_digest(row[1], readback.request_fingerprint):
                raise SystemIntakeLocked("Readback does not match the claimed intake")
            state = ("ACCEPTED" if readback.status == "ACCEPTED" else
                     "REJECTED" if readback.status in ("REJECTED", "CONTRACT_UNAVAILABLE") else "UNKNOWN")
            self._db.execute(
                "UPDATE temuflow_system_intake SET state=?, command_id=? WHERE idempotency_key=?",
                (state, command_id, lookup_key),
            )

    def record_only_receipt(self, *, kid: int) -> tuple[str, str, str, str, str, str | None]:
        p = self._policy
        if p.app_env != "stage" or p.account != "JV":
            raise SystemIntakeLocked("Record-only readback is unavailable")
        row = self._db.execute(
            """SELECT idempotency_key, request_fingerprint, record_only_request_id, state, command_id
               FROM temuflow_system_intake WHERE seller=? AND namespace=? AND kid=?
               AND policy_id=? AND policy_source=? AND record_only_request_id IS NOT NULL
               AND state IN ('SEND_STARTED', 'UNKNOWN', 'ACCEPTED', 'REJECTED')""",
            (p.seller, p.namespace, kid, p.policy_id, p.source),
        ).fetchone()
        if row is None:
            raise SystemIntakeLocked("Record-only readback is unavailable")
        return row[0], row[1], row[2], row[3], product_identity(p.namespace, kid), row[4]
