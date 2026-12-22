"""Bearer revalidation against the fixed internal WareHub staging backend only."""
from __future__ import annotations

import re

import httpx

from ..application.temuflow_intake_entitlement import VerifiedWareHubActor
from .http_client import HttpClient, RetryExhaustedError


_AUTH_ME_URL = "http://backend:8932/api/v1/auth/me"
_BEARER = re.compile(r"(?i:Bearer) ([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})")


class IdentityUnavailable(Exception):
    pass


def validate_bearer_header(value: str) -> str:
    if not isinstance(value, str) or not _BEARER.fullmatch(value):
        raise PermissionError("WareHub authentication required")
    return value


def revalidate_stage_actor(http: HttpClient, authorization: str, *, app_env: str) -> VerifiedWareHubActor:
    if app_env != "stage":
        raise PermissionError("WareHub authentication is unavailable outside stage")
    bearer = validate_bearer_header(authorization)
    try:
        reply = http.request("GET", _AUTH_ME_URL, headers={"Authorization": bearer, "Accept": "application/json"},
                             timeout_seconds=4, retries=0)
        if reply.status_code in (401, 403):
            raise PermissionError("WareHub authentication is required")
        if reply.status_code != 200:
            raise IdentityUnavailable
        return VerifiedWareHubActor.from_verified_auth_me(reply.json())
    except (httpx.HTTPError, RetryExhaustedError, ValueError):
        raise IdentityUnavailable from None
