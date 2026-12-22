"""Storage primitive only; no grant issuer, command entry point, or transport."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

from ..domain.temuflow import valid_gtin
from .temuflow_client import CommandKeyReadback, operation_request_fingerprint


_SCHEMA = """
CREATE TABLE temuflow_intake_once (
    grant_id TEXT PRIMARY KEY NOT NULL,
    actor TEXT NOT NULL,
    seller TEXT NOT NULL,
    kid INTEGER NOT NULL,
    ean TEXT NOT NULL,
    source_revision TEXT NOT NULL,
    external_product_id TEXT NOT NULL,
    if_match INTEGER NOT NULL,
    request_fingerprint TEXT NOT NULL,
    body_digest TEXT NOT NULL,
    request_body BLOB NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    expires_at INTEGER NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('PREPARED', 'SEND_STARTED', 'UNKNOWN', 'ACCEPTED', 'REJECTED')),
    command_id TEXT UNIQUE,
    UNIQUE (seller, kid),
    UNIQUE (seller, ean),
    UNIQUE (seller, external_product_id)
)
"""
_IDEMPOTENCY_KEY = re.compile(r"[A-Za-z0-9._:-]{8,128}")
_FINGERPRINT = re.compile(r"[a-f0-9]{64}")
_MAX_GRANT_SECONDS = 900


class CanaryLockedError(RuntimeError):
    pass


@dataclass(frozen=True)
class VerifiedIntakeGrant:
    """Data from a future trusted verifier; this class does not prove approval."""
    grant_id: UUID
    actor: str
    seller: str
    kid: int
    ean: str
    source_revision: str
    external_product_id: str
    if_match: int
    request_fingerprint: str
    expires_at: int


@dataclass(frozen=True)
class FrozenIntakeAttempt:
    body: bytes = field(repr=False)
    idempotency_key: str = field(repr=False)
    request_fingerprint: str
    if_match: int
    external_product_id: str


def _json_pairs(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON fields")
    return result


class CanaryIntakeJournal:
    """Dedicated, pre-provisioned SQLite file. No ordinary job tables or network."""
    def __init__(self, path: Path, *, enabled: bool, app_env: str):
        if enabled is not True or app_env != "stage":
            raise ValueError("Canary intake journal requires explicit enable and stage identity")
        if not path.is_absolute() or not path.is_file() or path.is_symlink() or path.stat().st_mode & 0o077:
            raise ValueError("Journal requires a private pre-provisioned regular file")
        stat = path.stat()
        folder = path.parent.stat()
        if stat.st_uid != os.geteuid() or stat.st_nlink != 1 or folder.st_uid != os.geteuid() or folder.st_mode & 0o077:
            raise ValueError("Journal requires a private service-owned directory and file")
        self._uri = path.resolve().as_uri() + "?mode=rw"

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._uri, uri=True)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA synchronous=FULL")
        return conn

    def initialize(self) -> None:
        """Explicit setup only; not called by any app startup or constructor."""
        with closing(self._connect()) as conn, conn:
            conn.execute(_SCHEMA)

    def prepare(self, grant: VerifiedIntakeGrant, *, body: bytes, idempotency_key: str, now: int) -> None:
        if (
            not isinstance(grant.grant_id, UUID) or not grant.actor.strip() or not grant.seller.strip()
            or type(grant.kid) is not int or not 0 < grant.kid < 2**63 or not valid_gtin(grant.ean)
            or not grant.source_revision.strip() or not _FINGERPRINT.fullmatch(grant.request_fingerprint)
            or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}:kid:" + str(grant.kid), grant.external_product_id)
            or type(grant.if_match) is not int or grant.if_match != 0
            or type(now) is not int or type(grant.expires_at) is not int
            or not 0 < grant.expires_at - now <= _MAX_GRANT_SECONDS
            or not _IDEMPOTENCY_KEY.fullmatch(idempotency_key)
            or not isinstance(body, bytes) or not 0 < len(body) <= 256 * 1024
        ):
            raise ValueError("Incomplete or invalid canary grant or request")
        value = json.loads(body.decode("utf-8"), object_pairs_hook=_json_pairs)
        product = value.get("product") if isinstance(value, dict) else None
        variants = product.get("variants") if isinstance(product, dict) else None
        if (
            not isinstance(product, dict) or value.get("operation") != "create"
            or type(value.get("revision")) is not int or value["revision"] != 1
            or product.get("product_id") != grant.external_product_id
            or not isinstance(variants, list) or len(variants) != 1 or not isinstance(variants[0], dict)
            or not valid_gtin(variants[0].get("ean"))
            or variants[0]["ean"].zfill(14) != grant.ean.zfill(14)
        ):
            raise ValueError("Canary body must match the approved single CREATE item")
        fingerprint = operation_request_fingerprint(
            external_product_id=grant.external_product_id, if_match=grant.if_match, body=value,
        )
        if not hmac.compare_digest(fingerprint, grant.request_fingerprint):
            raise ValueError("Canary request does not match approved fingerprint")
        try:
            with closing(self._connect()) as conn, conn:
                conn.execute(
                    """INSERT INTO temuflow_intake_once VALUES
                       (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PREPARED', NULL)""",
                    (str(grant.grant_id), grant.actor, grant.seller, grant.kid, grant.ean.zfill(14),
                     grant.source_revision, grant.external_product_id, grant.if_match, fingerprint,
                     hashlib.sha256(body).hexdigest(), body, idempotency_key, grant.expires_at),
                )
        except sqlite3.IntegrityError:
            raise CanaryLockedError("Grant, seller-item, or intake identity is already locked") from None

    def start_once(self, *, grant_id: UUID, actor: str, verified_source_revision: str, now: int) -> FrozenIntakeAttempt:
        if type(now) is not int or not actor.strip() or not verified_source_revision.strip():
            raise ValueError("Missing send-time actor or source evidence")
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                """SELECT * FROM temuflow_intake_once
                   WHERE grant_id=? AND actor=? AND source_revision=? AND expires_at>? AND state='PREPARED'""",
                (str(grant_id), actor, verified_source_revision, now),
            ).fetchone()
            if row is None or not hmac.compare_digest(hashlib.sha256(row["request_body"]).hexdigest(), row["body_digest"]):
                raise CanaryLockedError("Intake is unavailable or locked")
            conn.execute("UPDATE temuflow_intake_once SET state='SEND_STARTED' WHERE grant_id=?", (str(grant_id),))
            attempt = FrozenIntakeAttempt(row["request_body"], row["idempotency_key"], row["request_fingerprint"],
                                          row["if_match"], row["external_product_id"])
        return attempt

    def mark_unknown(self, grant_id: UUID) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "UPDATE temuflow_intake_once SET state='UNKNOWN' WHERE grant_id=? AND state='SEND_STARTED'",
                (str(grant_id),),
            )

    def record_readback(self, grant_id: UUID, *, lookup_key: str, readback: CommandKeyReadback) -> None:
        """Record provider evidence only; no result releases uniqueness or allows another send."""
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                """SELECT command_id, idempotency_key, request_fingerprint FROM temuflow_intake_once
                   WHERE grant_id=? AND state IN ('SEND_STARTED', 'UNKNOWN')""", (str(grant_id),),
            ).fetchone()
            if (row is None or not hmac.compare_digest(row["request_fingerprint"], readback.request_fingerprint)
                    or not hmac.compare_digest(row["idempotency_key"], lookup_key)
                    or row["command_id"] not in (None, str(readback.command_id))):
                raise CanaryLockedError("Provider readback does not match the locked request")
            state = ("ACCEPTED" if readback.status == "ACCEPTED" else
                     "REJECTED" if readback.status in ("REJECTED", "CONTRACT_UNAVAILABLE") else "UNKNOWN")
            conn.execute("UPDATE temuflow_intake_once SET state=?, command_id=? WHERE grant_id=?",
                         (state, str(readback.command_id), str(grant_id)))
