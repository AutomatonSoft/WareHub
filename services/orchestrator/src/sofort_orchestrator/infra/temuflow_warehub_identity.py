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


_JV_ELIGIBILITY_URL = "http://backend:8932/internal/temuflow/jv/employee-eligible"


def recheck_jv_employee(user_id: str, *, api_token: str, app_env: str) -> bool:
    """Ask the authoritative auth backend for exactly one current yes/no decision."""
    from uuid import UUID

    try:
        if (
            app_env != "stage" or not isinstance(api_token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", api_token)
            or not isinstance(user_id, str) or str(UUID(user_id)) != user_id or UUID(user_id).int == 0
        ):
            return False
    except ValueError:
        return False
    http = HttpClient(4, 0)
    try:
        result = http.request(
            "POST", _JV_ELIGIBILITY_URL, timeout_seconds=4, retries=0,
            headers={"X-WareHub-TEMUFlow-Eligibility-Token": api_token, "Accept": "application/json"},
            json={"user_id": user_id},
        )
        if (
            result.status_code != 200 or result.headers.get("cache-control") != "no-store"
            or result.headers.get("content-type", "").partition(";")[0] != "application/json"
        ):
            return False
        data = result.json()
        return isinstance(data, dict) and set(data) == {"eligible"} and data["eligible"] is True
    except (httpx.HTTPError, RetryExhaustedError, ValueError):
        return False
    finally:
        http.close()
