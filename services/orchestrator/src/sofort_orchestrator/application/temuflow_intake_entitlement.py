"""Approved WareHub employees may submit JV only under the configured stage policy."""
from __future__ import annotations

import re
from dataclasses import dataclass
from uuid import UUID


_IDENTIFIER = re.compile(r"[A-Za-z0-9._-]{1,64}")


@dataclass(frozen=True)
class VerifiedWareHubActor:
    user_id: UUID
    status: str

    @classmethod
    def from_verified_auth_me(cls, reply: dict) -> VerifiedWareHubActor:
        """Only for the response of a trusted authenticated WareHub backend call."""
        if not isinstance(reply, dict) or reply.get("status") != "approved":
            raise PermissionError("WareHub employee is not approved")
        raw_id = reply.get("id")
        try:
            if not isinstance(raw_id, str):
                raise ValueError
            identity = UUID(raw_id)
            if str(identity) != raw_id or identity.int == 0:
                raise ValueError
        except ValueError:
            raise PermissionError("WareHub employee identity is not verified") from None
        return cls(identity, "approved")


def allows_jv_intake(actor: VerifiedWareHubActor, *, seller: str, source: str, account: str) -> bool:
    """Caller binds the exact seller and source from trusted operator configuration."""
    return (
        isinstance(actor, VerifiedWareHubActor) and isinstance(actor.user_id, UUID)
        and actor.user_id.int != 0 and actor.status == "approved" and account == "JV"
        and isinstance(seller, str) and bool(_IDENTIFIER.fullmatch(seller))
        and isinstance(source, str) and bool(_IDENTIFIER.fullmatch(source))
    )
