"""Strict decoder for the provider's negative-only automatic-intake contract."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


CAPABILITY_PATH = "/capabilities/automatic-intake/"
CAPABILITY_VERSION = "1.3.0"
_SCOPES = frozenset({"products:read", "products:write"})
_REQUIRED = frozenset({
    "AUTOMATIC_PIPELINE_UNVERIFIED", "WORKER_ROLE_UNVERIFIED", "QUEUE_UNVERIFIED",
    "SAFETY_GATES_UNVERIFIED", "SCHEMA_COMPATIBILITY_UNVERIFIED", "OPERATOR_ACTIVATION_UNVERIFIED",
})
_KNOWN = _REQUIRED | {"POLICY_NOT_CONFIGURED", "WRITE_SCOPE_MISSING"}
_FIELDS = frozenset({
    "contract_version", "operation", "client_id", "source_id", "seller_id", "scopes",
    "policy_version", "ready", "blockers",
})


class CapabilityUnverified(ValueError):
    pass


def _positive_id(value: object) -> bool:
    return type(value) is int and 0 < value < 2**63


@dataclass(frozen=True)
class ExpectedAutomaticIntakeBinding:
    """Trusted owner-configured provider IDs, not values learned from the reply."""
    client_id: int
    source_id: int
    seller_id: int
    policy_version: int
    enabled: bool = False

    def require_enabled(self) -> None:
        if self.enabled is not True or not all(_positive_id(value) for value in (
            self.client_id, self.source_id, self.seller_id, self.policy_version,
        )):
            raise CapabilityUnverified("TEMUFLOW_CAPABILITY_BINDING_UNAVAILABLE")


@dataclass(frozen=True)
class AutomaticIntakeCapability:
    binding: ExpectedAutomaticIntakeBinding
    blockers: tuple[str, ...]
    ready: Literal[False] = False


def _token_list(value: object, allowed: frozenset[str]) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) and item in allowed for item in value):
        raise CapabilityUnverified("TEMUFLOW_CAPABILITY_UNVERIFIED")
    if len(value) != len(set(value)):
        raise CapabilityUnverified("TEMUFLOW_CAPABILITY_UNVERIFIED")
    return tuple(value)


def decode_automatic_intake_capability(
    payload: object, *, expected: ExpectedAutomaticIntakeBinding,
) -> AutomaticIntakeCapability:
    expected.require_enabled()
    if (
        not isinstance(payload, dict) or set(payload) != _FIELDS
        or payload["contract_version"] != CAPABILITY_VERSION or payload["operation"] != "create"
        # Provider OpenAPI 1.3.0 explicitly permits false only.
        or payload["ready"] is not False
    ):
        raise CapabilityUnverified("TEMUFLOW_CAPABILITY_UNVERIFIED")
    for field in ("client_id", "source_id", "seller_id", "policy_version"):
        if not _positive_id(payload[field]) or payload[field] != getattr(expected, field):
            raise CapabilityUnverified("TEMUFLOW_CAPABILITY_BINDING_MISMATCH")
    if set(_token_list(payload["scopes"], _SCOPES)) != _SCOPES:
        raise CapabilityUnverified("TEMUFLOW_CAPABILITY_SCOPE_MISSING")
    blockers = _token_list(payload["blockers"], _KNOWN)
    if set(blockers) != _REQUIRED:
        # Missing policy/scope contradict validated identities and scopes.
        raise CapabilityUnverified("TEMUFLOW_CAPABILITY_UNVERIFIED")
    return AutomaticIntakeCapability(expected, blockers)


EVIDENCE_PATH = "/capabilities/automatic-intake/evidence/"
EVIDENCE_V15_PATH = "/capabilities/automatic-intake/evidence-v1-5/"
RECORD_ONLY_EVIDENCE_PATHS = {
    "1.4.0": EVIDENCE_PATH, "1.5.0": EVIDENCE_V15_PATH,
    "1.6.0": "/capabilities/automatic-intake/evidence-v1-6/",
}
_EVIDENCE_FIELDS = _FIELDS | {"intake_ready", "target", "evidence_id"}
_TARGET_FIELDS = {"external_product_id", "work_item_id", "source_revision", "ean", "category_id"}


@dataclass(frozen=True)
class RecordOnlyBinding:
    client_id: int
    source_id: int
    seller_id: int
    policy_version: int | None
    enabled: bool = False
    contract_version: str = "1.4.0"


@dataclass(frozen=True)
class AcceptedTarget:
    external_product_id: str
    work_item_id: str
    source_revision: int
    ean: str
    category_id: str


@dataclass(frozen=True)
class AutomaticIntakeEvidence:
    binding: RecordOnlyBinding
    intake_ready: bool
    ready: bool
    target: AcceptedTarget | None
    evidence_id: str | None
    blockers: tuple[str, ...]


def decode_record_only_evidence(payload: object, *, expected: RecordOnlyBinding) -> AutomaticIntakeEvidence:
    import re
    from uuid import UUID

    def invalid():
        return CapabilityUnverified("TEMUFLOW_RECORD_ONLY_EVIDENCE_UNVERIFIED")

    if (
        expected.enabled is not True or not all(_positive_id(item) for item in (
            expected.client_id, expected.source_id, expected.seller_id,
        )) or (expected.policy_version is not None and not _positive_id(expected.policy_version))
        or not isinstance(payload, dict) or set(payload) != _EVIDENCE_FIELDS
        or expected.contract_version not in RECORD_ONLY_EVIDENCE_PATHS
        or payload["contract_version"] != expected.contract_version or payload["operation"] != "create"
        or type(payload["intake_ready"]) is not bool or type(payload["ready"]) is not bool
    ):
        raise invalid()
    for field in ("client_id", "source_id", "seller_id", "policy_version"):
        value = payload[field]
        if value != getattr(expected, field) or (value is not None and not _positive_id(value)):
            raise invalid()
    scopes = set(_token_list(payload["scopes"], _SCOPES))
    if "products:read" not in scopes or ((payload["intake_ready"] or payload["ready"]) and scopes != _SCOPES):
        raise invalid()
    blockers = _token_list(payload["blockers"], _KNOWN)
    target = payload["target"]
    if target is not None:
        if not isinstance(target, dict) or set(target) != _TARGET_FIELDS:
            raise invalid()
        work = target["work_item_id"]
        try:
            if not isinstance(work, str) or str(UUID(work)) != work or UUID(work).int == 0:
                raise invalid()
        except ValueError:
            raise invalid() from None
        for field, pattern in {
            "external_product_id": r"[A-Za-z0-9._:-]{1,128}", "ean": r"[0-9]{13}",
            "category_id": r"[1-9][0-9]*",
        }.items():
            if not isinstance(target[field], str) or not re.fullmatch(pattern, target[field]):
                raise invalid()
        if not _positive_id(target["source_revision"]):
            raise invalid()
        target = AcceptedTarget(**target)
    evidence_id = payload["evidence_id"]
    if expected.contract_version == "1.6.0" and (payload["ready"] or target is not None or evidence_id is not None):
        raise invalid()
    if payload["ready"]:
        if (target is None or blockers or expected.policy_version is None or not isinstance(evidence_id, str)
                or not re.fullmatch(r"[a-f0-9]{16}", evidence_id)):
            raise invalid()
    elif evidence_id is not None or not blockers:
        raise invalid()
    return AutomaticIntakeEvidence(expected, payload["intake_ready"], payload["ready"], target, evidence_id, blockers)
