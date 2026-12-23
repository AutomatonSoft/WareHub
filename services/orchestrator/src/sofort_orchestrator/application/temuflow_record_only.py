"""One record-only intake followed by scoped GET reconciliation; no publish authority."""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from dataclasses import replace
from uuid import uuid4

import httpx

from ..domain.temuflow import record_only_delivery_contract
from .temuflow_real_intake_boundary import correlated_readback, provisional_ack
from ..infra.temuflow_capability import (
    RECORD_ONLY_EVIDENCE_PATHS, AutomaticIntakeEvidence, CapabilityUnverified, RecordOnlyBinding, decode_record_only_evidence,
)
from ..infra.temuflow_client import (
    _COMMAND_KEY, _COMMAND_KEY_LOOKUP, _REAL_STAGE_ORIGIN, TemuflowError,
    _verified_readback, operation_request_fingerprint,
)
from ..infra.temuflow_system_claim import SystemIntakeClaim, SystemIntakeLedger


log = logging.getLogger(__name__)


def _diagnostic(stage: str, status: int | None = None) -> None:
    """Log only locally defined stage labels and bounded HTTP status, never upstream data."""
    if stage not in {"evidence_http", "evidence_transport", "evidence_payload",
                     "evidence_schema", "evidence_exchange", "intake_gate", "employee_gate"}:
        return
    safe_status = status if type(status) is int and 100 <= status <= 599 else None
    log.warning("TEMUFLOW_RECORD_ONLY_DIAGNOSTIC stage=%s status=%s", stage, safe_status)


def _record_only_request(claim: SystemIntakeClaim, *, contract_version: str = "1.4.0") -> tuple[str, dict[str, str]]:
    request_id = claim.record_only_request_id
    external_id = claim.external_product_id
    if (
        not isinstance(request_id, str) or not _COMMAND_KEY.fullmatch(request_id)
        or not _COMMAND_KEY.fullmatch(claim.idempotency_key) or request_id == claim.idempotency_key
        or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}:kid:[1-9][0-9]{0,18}", external_id)
        or type(claim.if_match) is not int or claim.if_match != 0
        or not isinstance(claim.request_body, bytes) or not 0 < len(claim.request_body) <= 256 * 1024
    ):
        raise TemuflowError(409, "TEMUFLOW_RECORD_ONLY_CLAIM_INVALID")
    try:
        body = json.loads(claim.request_body)
        if (
            body.get("operation") != "create" or type(body.get("revision")) is not int or body["revision"] != 1
            or body["product"]["product_id"] != external_id or len(body["product"]["variants"]) != 1
            or claim.contract_version != contract_version
            or record_only_delivery_contract(body) != contract_version
            or operation_request_fingerprint(external_product_id=external_id, if_match=0, body=body,
                                             record_only=True) != claim.request_fingerprint
        ):
            raise ValueError
    except (AttributeError, KeyError, TypeError, ValueError):
        raise TemuflowError(409, "TEMUFLOW_RECORD_ONLY_CLAIM_INVALID") from None
    headers = {
        "Content-Type": "application/json", "If-Match": '"0"', "X-WareHub-Record-Only": "true",
        "X-Request-Id": request_id, "Idempotency-Key": claim.idempotency_key,
    }
    if contract_version != "1.4.0":
        headers["X-WareHub-Contract-Version"] = contract_version
    return f"/products/{external_id}/operations/", headers


class RecordOnlyIntake:
    """Trusted application caller, intentionally not registered as a route or task."""

    def __init__(self, *, enabled: bool = False, app_env: str, api_key: str,
                 timeout_seconds: float, binding: RecordOnlyBinding):
        if (
            enabled is not True or app_env != "stage" or binding.enabled is not True
            or binding.contract_version not in RECORD_ONLY_EVIDENCE_PATHS
            or not isinstance(api_key, str) or not re.fullmatch(r"[A-Za-z0-9._~+/-]{1,512}={0,2}", api_key)
            or not 0 < timeout_seconds <= 30
        ):
            raise ValueError("Stage record-only intake is not enabled")
        self._key = api_key
        self._timeout = timeout_seconds
        self._binding = binding
        self._evidence_path = RECORD_ONLY_EVIDENCE_PATHS[binding.contract_version]

    def _exchange(self, method: str, path: str, headers: dict[str, str], body: bytes | None = None):
        if not (
            (method == "GET" and body is None and (
                path in (self._evidence_path, _COMMAND_KEY_LOOKUP)
                or re.fullmatch(r"/products/[A-Za-z0-9._-]{1,64}:kid:[1-9][0-9]{0,18}/", path)
            ))
            or (method == "POST" and isinstance(body, bytes)
                and headers.get("X-WareHub-Record-Only") == "true"
                and headers.get("X-WareHub-Contract-Version") == (
                    self._binding.contract_version if self._binding.contract_version != "1.4.0" else None
                )
                and re.fullmatch(r"/products/[A-Za-z0-9._-]{1,64}:kid:[1-9][0-9]{0,18}/operations/", path))
        ):
            raise TemuflowError(405, "TEMUFLOW_RECORD_ONLY_ROUTE_REFUSED")
        # This is a private transport for fixed paths constructed by this module.
        # One request per call, including on timeout/5xx; no subclient retries.
        try:
            with httpx.Client(
                timeout=self._timeout, trust_env=False, follow_redirects=False, verify=True,
            ) as client:
                with client.stream(
                    method, _REAL_STAGE_ORIGIN + "/api/external/v1" + path,
                    headers={**headers, "Accept": "application/json", "Authorization": f"Bearer {self._key}"},
                    content=body,
                ) as response:
                    if (method == "GET" and response.status_code != 200) or (
                        method == "POST" and response.status_code != 202
                    ):
                        if path == self._evidence_path:
                            _diagnostic("evidence_http", response.status_code)
                        raise TemuflowError(response.status_code, "TEMUFLOW_RECORD_ONLY_OUTCOME_UNVERIFIED")
                    if response.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
                        raise TemuflowError(502, "TEMUFLOW_RECORD_ONLY_OUTCOME_UNVERIFIED")
                    if path in (self._evidence_path, _COMMAND_KEY_LOOKUP):
                        directives = {part.strip().lower() for part in response.headers.get("cache-control", "").split(",")}
                        if "no-store" not in directives:
                            raise TemuflowError(502, "TEMUFLOW_RECORD_ONLY_OUTCOME_UNVERIFIED")
                    content = bytearray()
                    for part in response.iter_bytes(chunk_size=16384):
                        content.extend(part)
                        if len(content) > 262144:
                            raise TemuflowError(502, "TEMUFLOW_RECORD_ONLY_OUTCOME_UNVERIFIED")
                    data = json.loads(content)
                    if not isinstance(data, dict):
                        raise ValueError
                    return response.status_code, data
        except httpx.HTTPError:
            if path == self._evidence_path:
                _diagnostic("evidence_transport")
            raise TemuflowError(502, "TEMUFLOW_RECORD_ONLY_OUTCOME_UNVERIFIED") from None
        except ValueError:
            if path == self._evidence_path:
                _diagnostic("evidence_payload")
            raise TemuflowError(502, "TEMUFLOW_RECORD_ONLY_OUTCOME_UNVERIFIED") from None

    def evidence(self, *, readback_only: bool = False) -> AutomaticIntakeEvidence:
        try:
            _, payload = self._exchange("GET", self._evidence_path, {"X-Request-Id": str(uuid4())})
            # Activation may install/rotate the provider policy after accepting intake.
            # Only readback may observe that evolved policy; every POST requires the pinned value.
            expected = (replace(self._binding, policy_version=payload.get("policy_version"))
                        if readback_only else self._binding)
            return decode_record_only_evidence(payload, expected=expected)
        except CapabilityUnverified:
            _diagnostic("evidence_schema")
            raise TemuflowError(503, "TEMUFLOW_RECORD_ONLY_EVIDENCE_UNVERIFIED") from None
        except TemuflowError as exc:
            _diagnostic("evidence_exchange", exc.status)
            raise TemuflowError(503, "TEMUFLOW_RECORD_ONLY_EVIDENCE_UNVERIFIED") from None

    def send_first(
        self, ledger: SystemIntakeLedger, *, kid: int, source_revision: int, verified_current_digest: str,
        authorize_send: Callable[[], bool],
    ):
        """Trusted inputs only: caller supplies a recomputed digest and previously prepared intent."""
        if self._binding.contract_version != "1.6.0":
            raise TemuflowError(409, "TEMUFLOW_LEGACY_RECORD_ONLY_READBACK_ONLY")
        evidence = self.evidence()
        # A configured accepted target never opens a POST gate, even if both bits say true.
        if not evidence.intake_ready or evidence.ready or evidence.target is not None:
            _diagnostic("intake_gate", 409)
            raise TemuflowError(409, "TEMUFLOW_RECORD_ONLY_INTAKE_NOT_AVAILABLE")
        if authorize_send() is not True:
            _diagnostic("employee_gate", 403)
            raise TemuflowError(403, "WAREHUB_JV_EMPLOYEE_NOT_ELIGIBLE")
        claim = ledger.start_once(kid=kid, source_revision=source_revision,
                                  verified_current_digest=verified_current_digest, require_record_only=True)
        ack = None
        try:
            path, headers = _record_only_request(claim, contract_version=self._binding.contract_version)
            status, data = self._exchange("POST", path, headers, claim.request_body)
            ack = provisional_ack(claim, http_status=status, response=data)
        except TemuflowError:
            # SEND_STARTED is irreversible and there is no replay API.
            pass
        return self._poll(ledger, kid=kid, claim=claim, acknowledgement=ack)

    def poll(self, ledger: SystemIntakeLedger, *, kid: int):
        self.evidence(readback_only=True)  # Verify client/source/seller; policy can evolve after intake.
        return self._poll(ledger, kid=kid)

    def accepted_product(self, ledger: SystemIntakeLedger, *, kid: int):
        command = self.poll(ledger, kid=kid)
        key, fingerprint, correlation_id, state, external_id, _ = ledger.record_only_receipt(kid=kid)
        if state != "ACCEPTED" or command is None or command.status != "ACCEPTED":
            raise TemuflowError(409, "TEMUFLOW_RECORD_ONLY_ACCEPTANCE_UNVERIFIED")
        _, product = self._exchange("GET", f"/products/{external_id}/", {"X-Request-Id": str(uuid4())})
        if (product.get("external_product_id") != external_id or type(product.get("revision")) is not int
                or product["revision"] != 1 or type(product.get("version")) is not int
                or product["version"] != 1 or not isinstance(product.get("publication"), dict)):
            raise TemuflowError(502, "TEMUFLOW_RECORD_ONLY_ACCEPTANCE_UNVERIFIED")
        from .temuflow_real_status import project_real_publication
        claim = SystemIntakeClaim(key, b"", external_id, 1, fingerprint,
                                  record_only_request_id=correlation_id)
        return project_real_publication(claim, exact_command=command, product=product)

    def _poll(self, ledger, *, kid, claim=None, acknowledgement=None):
        key, fingerprint, correlation_id, state, _, stored_command = ledger.record_only_receipt(kid=kid)
        if (not _COMMAND_KEY.fullmatch(key) or not _COMMAND_KEY.fullmatch(correlation_id)
                or key == correlation_id or (claim is not None and claim.idempotency_key != key)):
            raise TemuflowError(409, "TEMUFLOW_RECORD_ONLY_CLAIM_INVALID")
        try:
            _, data = self._exchange("GET", _COMMAND_KEY_LOOKUP, {
                "X-Request-Id": str(uuid4()), "Idempotency-Key": key,
            })
            result = _verified_readback(data, fingerprint)
            if result.command_id.int == 0 or (stored_command is not None and str(result.command_id) != stored_command):
                result = None
            if claim is not None:
                result = correlated_readback(claim, acknowledgement=acknowledgement, exact_lookup=result)
        except TemuflowError:
            result = None
        if state in ("SEND_STARTED", "UNKNOWN"):
            ledger.reconcile(kid=kid, lookup_key=key, readback=result)
        return result
