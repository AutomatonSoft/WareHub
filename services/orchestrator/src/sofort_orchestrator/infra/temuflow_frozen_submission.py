"""Authoritative snapshot + local intent identity; no sender, auth route or worker."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass, field

from ..domain.temuflow import SplitFulfillment, TemuAllocatedIdentity, TemuflowDraft, operation_payload, product_identity, stock_only_warehub_intake, valid_available_quantity, valid_gtin
from .temuflow_client import operation_request_fingerprint


FROZEN_SUBMISSION_SCHEMA = """
CREATE TABLE temuflow_frozen_submission (
    seller TEXT NOT NULL,
    namespace TEXT NOT NULL,
    kid INTEGER NOT NULL,
    source_revision INTEGER NOT NULL CHECK (source_revision > 0),
    source_digest TEXT NOT NULL,
    frozen_source BLOB NOT NULL,
    request_body BLOB NOT NULL,
    request_fingerprint TEXT NOT NULL,
    submitted_by TEXT NOT NULL,
    policy_source TEXT NOT NULL,
    owner_policy_id TEXT NOT NULL,
    PRIMARY KEY (seller, namespace, kid, source_revision),
    UNIQUE (seller, namespace, kid, source_digest)
)
"""
_IDENTITY = re.compile(r"[A-Za-z0-9._-]{1,64}")


def _freeze(value: dict) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


@dataclass(frozen=True)
class FrozenSubmission:
    source_revision: int
    source_digest: str
    request_body: bytes = field(repr=False)
    request_fingerprint: str


class PendingFrozenConflict(ValueError):
    """An allocated pilot slot already has a different possibly-sendable payload."""


def freeze_submission(
    connection: sqlite3.Connection, *, enabled: bool, app_env: str, seller: str, namespace: str,
    kid: int, selected_ean: str, draft_input: dict, trusted_inventory: dict,
    submitted_by: str, owner_policy_id: str, policy_source: str,
) -> FrozenSubmission:
    """Persist once on a pre-provisioned private SQLite store; no queue or transport.

    Policy identifiers must come from server config; inventory must come from the
    internal service snapshot endpoint, never the browser. Input is not authorization.
    """
    if enabled is not True or app_env != "stage":
        raise ValueError("TEMUFLOW intent freezing is not enabled on stage")
    if not all(_IDENTITY.fullmatch(part) for part in (submitted_by, owner_policy_id, policy_source)):
        raise ValueError("Pending intent requires an authenticated subject and owner policy identity")
    if not _IDENTITY.fullmatch(seller) or not _IDENTITY.fullmatch(namespace) or type(kid) is not int or not 0 < kid < 2**63:
        raise ValueError("Invalid policy source or KID")
    allocated = trusted_inventory.get("schema") == "warehub-temu-inventory-v2"
    if (
        trusted_inventory.get("schema") not in ("warehub-inventory-v1", "warehub-temu-inventory-v2")
        or type(trusted_inventory.get("kid_id")) is not int or trusted_inventory["kid_id"] != kid
        or trusted_inventory.get("account") not in ("JV", "XL", "CH")
        or not valid_available_quantity(trusted_inventory.get("available_quantity"))
        or not isinstance(eans := trusted_inventory.get("eans"), list)
        or not all(isinstance(ean, str) for ean in eans)
        or not isinstance(selected_ean, str) or not valid_gtin(selected_ean)
    ):
        raise ValueError("Invalid authoritative WareHub inventory snapshot")
    eans = sorted(set(eans))
    matched = next((ean for ean in eans if valid_gtin(ean) and ean.zfill(14) == selected_ean.zfill(14)), None)
    if matched is None:
        raise ValueError("Selected EAN is not linked to this KID")
    draft = stock_only_warehub_intake(TemuflowDraft.model_validate(draft_input))
    if draft.operation != "create" or not all((draft.fulfillment, draft.source_price, draft.images)):
        raise ValueError("A CREATE snapshot requires explicit price, delivery and images")
    allocation = None
    if allocated:
        allocation = TemuAllocatedIdentity.model_validate(trusted_inventory.get("allocation"))
        if trusted_inventory["account"] != "JV" or allocation.source_ean != selected_ean or (
            set(eans) != {allocation.source_ean, allocation.temu_ean}
        ):
            raise ValueError("Allocated TEMU proof does not match the authoritative JV snapshot")
        matched = selected_ean
    external_id = product_identity(namespace, kid)
    body = operation_payload(draft, product_id=external_id, revision=1, ean=matched,
                             availability=trusted_inventory["available_quantity"], allocation=allocation)
    frozen = _freeze({
        "schema": "warehub-create-intent-v1", "seller": seller, "namespace": namespace, "source": policy_source,
        "inventory": {"kid_id": kid, "account": trusted_inventory["account"], "eans": eans, "available_quantity": trusted_inventory["available_quantity"]},
        "request": body,
        **({"contract_version": "1.6.0"} if allocated else
           {"contract_version": "1.5.0"} if isinstance(draft.fulfillment, SplitFulfillment) else {}),
    })
    request_body = _freeze(body)
    if len(request_body) > 256 * 1024:
        raise ValueError("Frozen request body exceeds provider limit")
    digest = hashlib.sha256(frozen).hexdigest()
    fingerprint = operation_request_fingerprint(external_product_id=external_id, if_match=0, body=body)
    prefix = (seller, namespace, kid)
    if connection.in_transaction:
        raise ValueError("Intent freezing owns its SQLite transaction")
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute(
            """SELECT source_revision, request_body, request_fingerprint, frozen_source
               FROM temuflow_frozen_submission WHERE seller=? AND namespace=? AND kid=? AND source_digest=?""",
            (*prefix, digest),
        ).fetchone()
        if existing is not None:
            if (existing[1], existing[2], existing[3]) != (request_body, fingerprint, frozen):
                raise ValueError("Stored intent does not match the frozen source")
            return FrozenSubmission(existing[0], digest, request_body, fingerprint)
        # V1.6 is one pilot KID per seller, even if configuration changes
        # its namespace. Check inside BEGIN IMMEDIATE before inserting.
        if allocated and (connection.execute(
            "SELECT 1 FROM temuflow_frozen_submission WHERE seller=? AND kid=? "
            "UNION ALL SELECT 1 FROM temuflow_system_intake WHERE seller=? AND kid=? LIMIT 1",
            (seller, kid, seller, kid),
        ).fetchone() is not None):
            raise PendingFrozenConflict("Allocated pending intent already exists")
        revision = connection.execute(
            """SELECT COALESCE(MAX(source_revision), 0)+1 FROM temuflow_frozen_submission
               WHERE seller=? AND namespace=? AND kid=?""", prefix,
        ).fetchone()[0]
        connection.execute("INSERT INTO temuflow_frozen_submission VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           (*prefix, revision, digest, frozen, request_body, fingerprint, submitted_by, policy_source, owner_policy_id))
        return FrozenSubmission(revision, digest, request_body, fingerprint)
