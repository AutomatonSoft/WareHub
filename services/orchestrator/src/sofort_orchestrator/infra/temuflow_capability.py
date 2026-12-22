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
