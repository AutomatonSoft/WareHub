"""Fail-closed provider capability boundary and pure reconciliation guards."""
from __future__ import annotations

import hmac
from dataclasses import dataclass
from uuid import UUID

from ..infra.temuflow_client import CommandKeyReadback
from ..infra.temuflow_system_claim import SystemIntakeClaim


class ProviderIntakePreflightUnavailable(RuntimeError):
    pass


def require_provider_automatic_intake_preflight() -> None:
    """Provider v1.2.0 has no authenticated exact automatic policy attestation."""
    raise ProviderIntakePreflightUnavailable("TEMUFLOW_AUTOMATIC_INTAKE_PREFLIGHT_UNAVAILABLE")


@dataclass(frozen=True)
class ProvisionalAcknowledgement:
    command_id: UUID


def provisional_ack(
    claim: SystemIntakeClaim, *, http_status: int, response: object,
) -> ProvisionalAcknowledgement | None:
    """A 202 can identify a command, but can't prove fingerprint or publication."""
    if http_status != 202 or not isinstance(response, dict):
        return None
    command = response.get("command_id")
    if (
        response.get("external_product_id") != claim.external_product_id
        or type(response.get("revision")) is not int or response["revision"] != 1
        or type(response.get("version")) is not int or response["version"] != 1
        or not isinstance(command, str)
    ):
        return None
    try:
        command_id = UUID(command)
    except ValueError:
        return None
    return ProvisionalAcknowledgement(command_id) if str(command_id) == command and command_id.int != 0 else None


def correlated_readback(
    claim: SystemIntakeClaim, *, acknowledgement: ProvisionalAcknowledgement | None,
    exact_lookup: CommandKeyReadback | None,
) -> CommandKeyReadback | None:
    """The caller must obtain exact_lookup using this claim's key, not POST retries."""
    if exact_lookup is None or not hmac.compare_digest(claim.request_fingerprint, exact_lookup.request_fingerprint):
        return None
    if acknowledgement is not None and acknowledgement.command_id != exact_lookup.command_id:
        return None
    return exact_lookup
