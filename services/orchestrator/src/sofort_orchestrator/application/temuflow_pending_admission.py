"""Internal admission boundary only. No HTTP route, sender, or worker."""
from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass

from ..infra.temuflow_frozen_submission import freeze_submission
from .temuflow_intake_entitlement import VerifiedWareHubActor, allows_jv_intake


@dataclass(frozen=True)
class PendingIntakePolicy:
    """Loaded through trusted server configuration, never parsed from a request."""
    policy_id: str
    seller: str
    source: str
    namespace: str
    account: str
    app_env: str = ""
    enabled: bool = False


@dataclass(frozen=True)
class LocalPendingIntent:
    source_revision: int


class PendingIntakeAdmission:
    def __init__(
        self, *, policy: PendingIntakePolicy,
        read_authoritative_inventory: Callable[[int], dict],
    ):
        self._policy = policy
        self._read_authoritative_inventory = read_authoritative_inventory

    def admit(
        self, connection: sqlite3.Connection, *, actor: VerifiedWareHubActor,
        kid: int, selected_ean: str, draft_input: dict,
    ) -> LocalPendingIntent:
        """Actor comes from verified auth, never an asserted network header."""
        policy = self._policy
        if policy.enabled is not True or policy.app_env != "stage":
            raise PermissionError("TEMUFLOW pending intake is disabled")
        if (type(kid) is not int or not 0 < kid < 2**63
                or not allows_jv_intake(actor, seller=policy.seller, source=policy.source, account=policy.account)):
            raise PermissionError("TEMUFLOW marketplace submission is not authorized")
        inventory = self._read_authoritative_inventory(kid)
        if not isinstance(inventory, dict) or inventory.get("account") != policy.account:
            raise PermissionError("TEMUFLOW inventory account does not match seller policy")
        frozen = freeze_submission(
            connection, enabled=policy.enabled, app_env=policy.app_env, seller=policy.seller,
            namespace=policy.namespace, kid=kid, selected_ean=selected_ean, draft_input=draft_input,
            trusted_inventory=inventory, submitted_by=str(actor.user_id), owner_policy_id=policy.policy_id, policy_source=policy.source,
        )
        return LocalPendingIntent(frozen.source_revision)
