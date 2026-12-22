"""Internal admission boundary only. No HTTP route, sender, or worker."""
from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass

from ..infra.temuflow_frozen_submission import freeze_submission


@dataclass(frozen=True)
class PendingIntakePolicy:
    """Loaded through trusted server configuration, never parsed from a request."""
    policy_id: str
    seller: str
    namespace: str
    app_env: str = ""
    enabled: bool = False


@dataclass(frozen=True)
class LocalPendingIntent:
    source_revision: int


class PendingIntakeAdmission:
    def __init__(
        self, *, policy: PendingIntakePolicy,
        has_marketplace_permission: Callable[[str, str, int], bool],
        read_authoritative_inventory: Callable[[int], dict],
    ):
        # Both callable dependencies must be server-owned; no permissive defaults.
        self._policy = policy
        self._has_marketplace_permission = has_marketplace_permission
        self._read_authoritative_inventory = read_authoritative_inventory

    def admit(
        self, connection: sqlite3.Connection, *, verified_subject_id: str,
        kid: int, selected_ean: str, draft_input: dict,
    ) -> LocalPendingIntent:
        """Subject comes from verified auth, never an asserted network header."""
        policy = self._policy
        if policy.enabled is not True or policy.app_env != "stage":
            raise PermissionError("TEMUFLOW pending intake is disabled")
        if (
            not isinstance(verified_subject_id, str) or not verified_subject_id.strip()
            or type(kid) is not int or not 0 < kid < 2**63
            or self._has_marketplace_permission(verified_subject_id, policy.seller, kid) is not True
        ):
            raise PermissionError("TEMUFLOW marketplace submission is not authorized")
        frozen = freeze_submission(
            connection, enabled=policy.enabled, app_env=policy.app_env, seller=policy.seller,
            namespace=policy.namespace, kid=kid, selected_ean=selected_ean, draft_input=draft_input,
            trusted_inventory=self._read_authoritative_inventory(kid), submitted_by=verified_subject_id,
            owner_policy_id=policy.policy_id,
        )
        return LocalPendingIntent(frozen.source_revision)
