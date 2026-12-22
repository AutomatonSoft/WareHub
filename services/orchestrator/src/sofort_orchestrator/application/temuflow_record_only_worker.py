"""Dormant JV system runner for one owner-pinned WareHub record-only intent."""
from __future__ import annotations

import asyncio
import fcntl
import hashlib
import hmac
import json
import logging
import os
import stat
import re
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path
from uuid import UUID

from ..domain.temuflow import TemuAllocatedIdentity, record_only_delivery_contract, product_identity, valid_available_quantity, valid_gtin
from ..infra.http_client import HttpClient
from ..infra.settings import settings
from ..infra.temuflow_capability import RECORD_ONLY_EVIDENCE_PATHS, RecordOnlyBinding
from ..infra.temuflow_client import operation_request_fingerprint
from ..infra.temuflow_frozen_submission import _freeze
from ..infra.temuflow_journal_provision import JOURNAL, LOCK_NAME
from ..infra.temuflow_system_claim import SystemIntakeLedger
from ..infra.temuflow_warehub_identity import recheck_jv_employee
from .temuflow_record_only import RecordOnlyIntake
from .temuflow_pending_admission import PendingIntakePolicy

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class PilotPin:
    kid: int
    local_source_revision: int
    ean: str
    category_id: str
    source_digest: str
    provider_fingerprint: str
    submitter_id: str
    client_id: int
    source_id: int
    seller_id: int
    policy_version: int | None
    contract_version: str = "1.4.0"
    source_ean: str | None = None
    temu_allocation_id: str | None = None
    available_quantity: int | None = None

    def __post_init__(self):
        for value in (self.kid, self.local_source_revision, self.client_id, self.source_id, self.seller_id):
            if type(value) is not int or not 0 < value < 2**63:
                raise ValueError("Record-only pilot identity unavailable")
        if self.policy_version is not None and (type(self.policy_version) is not int or not 0 < self.policy_version < 2**63):
            raise ValueError("Record-only pilot identity unavailable")
        if self.contract_version == "1.6.0":
            TemuAllocatedIdentity(source_ean=self.source_ean, temu_ean=self.ean, temu_allocation_id=self.temu_allocation_id)
            if not valid_available_quantity(self.available_quantity) or self.available_quantity == 0:
                raise ValueError("Record-only allocated quantity unavailable")
        elif any(value is not None for value in (self.source_ean, self.temu_allocation_id, self.available_quantity)):
            raise ValueError("Legacy readback requires the legacy pin")
        if self.contract_version not in RECORD_ONLY_EVIDENCE_PATHS:
            raise ValueError("Record-only contract version unavailable")
        if (
            not isinstance(self.ean, str) or not re.fullmatch(r"[0-9]{13}", self.ean)
            or not valid_gtin(self.ean) or not isinstance(self.category_id, str)
            or not re.fullmatch(r"[1-9][0-9]{0,17}", self.category_id)
            or not all(isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value)
                       for value in (self.source_digest, self.provider_fingerprint))
            or not isinstance(self.submitter_id, str)
            or str(UUID(self.submitter_id)) != self.submitter_id or UUID(self.submitter_id).int == 0
        ):
            raise ValueError("Record-only pilot identity unavailable")

    @classmethod
    def load(cls, raw: str) -> PilotPin:
        def unique(pairs):
            data = dict(pairs)
            if len(data) != len(pairs):
                raise ValueError("Duplicate pilot pin")
            return data
        if not raw or len(raw) > 4096:
            raise ValueError("Record-only pilot identity unavailable")
        return cls(**json.loads(raw, object_pairs_hook=unique))


def verified_digest(pin: PilotPin, policy: PendingIntakePolicy, stored: tuple, inventory: dict) -> str:
    """Recompute authority from live WareHub inventory and the immutable employee draft."""
    digest, frozen_bytes, body_bytes, actor = stored
    frozen, body = json.loads(frozen_bytes), json.loads(body_bytes)
    product = body["product"]
    variant, = product["variants"]
    if type(inventory.get("kid_id")) is not int or inventory["kid_id"] != pin.kid:
        raise ValueError("WareHub inventory identity drifted")
    eans = inventory.get("eans")
    available = inventory.get("available_quantity")
    allocated = pin.contract_version == "1.6.0"
    code_key = "temu_ean" if allocated else "ean"
    expected_allocation = {"source_ean": pin.source_ean, "temu_ean": pin.ean, "temu_allocation_id": pin.temu_allocation_id}
    if (
        actor != pin.submitter_id
        or inventory.get("schema") != ("warehub-temu-inventory-v2" if allocated else "warehub-inventory-v1")
        or inventory.get("account") != "JV"
        or (allocated and (inventory.get("allocation") != expected_allocation or pin.available_quantity != available
                          or any(variant.get(key) != value for key, value in expected_allocation.items())))
        or not isinstance(eans, list) or not all(isinstance(ean, str) for ean in eans)
        or not any(valid_gtin(ean) and ean.zfill(14) == pin.ean.zfill(14) for ean in eans)
        or not valid_available_quantity(available) or variant.get("available_quantity") != available
        or variant.get(code_key) != pin.ean or product.get("category_id") != pin.category_id
        or body.get("operation") != "create" or type(body.get("revision")) is not int or body["revision"] != 1
        or product.get("product_id") != product_identity(policy.namespace, pin.kid)
        or body != frozen.get("request") or _freeze(body) != body_bytes
        or record_only_delivery_contract(body) != pin.contract_version
        or frozen.get("contract_version", "1.4.0") != pin.contract_version
    ):
        raise ValueError("The pinned WareHub source or submitter changed")
    refreshed = {
        "schema": "warehub-create-intent-v1", "seller": policy.seller, "namespace": policy.namespace,
        "source": policy.source, "inventory": {
            "kid_id": pin.kid, "account": "JV", "eans": sorted(set(eans)), "available_quantity": available,
        },
        "request": body,
        **({"contract_version": pin.contract_version} if pin.contract_version != "1.4.0" else {}),
    }
    encoded = _freeze(refreshed)
    recomputed = hashlib.sha256(encoded).hexdigest()
    if (
        encoded != frozen_bytes or not hmac.compare_digest(pin.source_digest, recomputed)
        or not hmac.compare_digest(digest, recomputed)
        or not hmac.compare_digest(pin.provider_fingerprint, operation_request_fingerprint(
            external_product_id=product["product_id"], if_match=0, body=body, record_only=True,
        ))
    ):
        raise ValueError("The pinned WareHub request changed")
    return recomputed


def tick(*, read_policy, open_store, read_inventory):
    # A single active runner per persistent volume, not a process-local mutex.
    if Path(settings.temuflow_pending_store_path) != JOURNAL:
        raise ValueError("Record-only worker requires the fixed Stage durable journal")
    path = JOURNAL.parent / LOCK_NAME
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        metadata = os.fstat(fd)
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.geteuid()
                or metadata.st_mode & 0o077 or metadata.st_nlink != 1):
            raise ValueError("Unsafe record-only runner lock")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        _owned_tick(read_policy=read_policy, open_store=open_store, read_inventory=read_inventory)
    finally:
        os.close(fd)


def _owned_tick(*, read_policy, open_store, read_inventory):
    # Runtime callbacks are already used by the trusted authenticated pending route.
    policy = read_policy()
    pin = PilotPin.load(settings.temuflow_record_only_pilot)
    send = (settings.temuflow_record_only_send_enabled and policy.enabled is True
            and pin.contract_version == "1.6.0" and settings.temuflow_v16_kid_id == str(pin.kid))
    with closing(open_store(Path(settings.temuflow_pending_store_path))) as db:
        # Explicitly provision the persistent journal; never run DDL on service start.
        ledger = SystemIntakeLedger(db, policy=policy, claim_enabled=send, record_only_enabled=True,
                                    record_only_contract=pin.contract_version)
        existing = db.execute(
            """SELECT state, source_revision, source_digest, request_fingerprint, record_only_request_id, record_only_status
               FROM temuflow_system_intake WHERE seller=? AND namespace=? AND kid=? AND policy_id=? AND policy_source=?""",
            (policy.seller, policy.namespace, pin.kid, policy.policy_id, policy.source),
        ).fetchone()
        client = RecordOnlyIntake(
            enabled=True, app_env=settings.app_env, api_key=settings.temuflow_record_only_api_key,
            timeout_seconds=8, binding=RecordOnlyBinding(
                pin.client_id, pin.source_id, pin.seller_id, pin.policy_version, enabled=True,
                contract_version=pin.contract_version,
            ),
        )
        if existing is not None:
            state, revision, digest, fingerprint, correlation_id, saved_status = existing
            if (revision != pin.local_source_revision or digest != pin.source_digest
                    or fingerprint != pin.provider_fingerprint or not correlation_id):
                return
            if state in {"SEND_STARTED", "UNKNOWN"}:
                client.poll(ledger, kid=pin.kid)
                return
            if state == "ACCEPTED":
                if saved_status and json.loads(saved_status).get("state") in {"create_confirmed", "create_rejected"}:
                    return
                status = client.accepted_product(ledger, kid=pin.kid)
                with db:
                    db.execute(
                        """UPDATE temuflow_system_intake SET record_only_status=?
                           WHERE seller=? AND namespace=? AND kid=? AND record_only_request_id=? AND state='ACCEPTED' AND record_only_status IS ?""",
                        (json.dumps(asdict(status), separators=(",", ":")), policy.seller, policy.namespace,
                         pin.kid, correlation_id, saved_status),
                    )
                return
            if state != "PREPARED":
                return
        if not send:
            return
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
            return
        http = HttpClient(4, 0)
        try:
            current_inventory = read_inventory(http, pin.kid)
        finally:
            http.close()
        current_digest = verified_digest(pin, policy, frozen, current_inventory)
        if existing is None:
            ledger.prepare(kid=pin.kid, source_revision=pin.local_source_revision,
                           verified_current_digest=current_digest)
        client.send_first(ledger, kid=pin.kid, source_revision=pin.local_source_revision,
                          verified_current_digest=current_digest,
                          authorize_send=lambda: recheck_jv_employee(
                              pin.submitter_id, api_token=settings.temuflow_jv_eligibility_token, app_env=settings.app_env,
                          ))


async def run_record_only_worker(**deps):
    while True:
        try:
            await asyncio.to_thread(tick, **deps)
        except Exception:
            # No raw exceptions: they can contain upstream data or credentials.
            log.warning("TEMUFLOW_RECORD_ONLY_TICK_DEFERRED")
        await asyncio.sleep(60)
