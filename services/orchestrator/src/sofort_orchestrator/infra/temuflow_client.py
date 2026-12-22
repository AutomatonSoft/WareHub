from __future__ import annotations

import hashlib
import hmac
import json
import re
from dataclasses import dataclass, field
from typing import Literal, cast
from urllib.parse import quote, urlsplit
from uuid import UUID

import httpx

from .http_client import HttpClient, RetryExhaustedError
from .temuflow_capability import (
    CAPABILITY_PATH, AutomaticIntakeCapability, CapabilityUnverified, ExpectedAutomaticIntakeBinding,
    decode_automatic_intake_capability,
)


class TemuflowError(Exception):
    def __init__(self, status: int, code: str, fields: list[dict] | None = None):
        super().__init__(code)
        self.status = status
        self.code = code
        self.fields = fields or []


def _safe_code(value: object, fallback: str) -> str:
    return value if isinstance(value, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,100}", value) else fallback


class TemuflowClient:
    def __init__(self, http: HttpClient, *, origin: str, api_key: str, timeout: float):
        url = urlsplit(origin)
        if (
            url.scheme not in {"http", "https"} or url.hostname not in {"127.0.0.1", "::1"}
            or url.username is not None or url.path not in {"", "/"} or url.query or url.fragment
            or not api_key or not 0 < timeout <= 60
        ):
            raise ValueError("TEMUFLOW mock mode requires a loopback origin, a test key and a bounded timeout")
        self._configure(http, origin, api_key, timeout)

    def _configure(self, http: HttpClient, origin: str, api_key: str, timeout: float) -> None:
        self.http = http
        self.base = origin.rstrip("/") + "/api/external/v1"
        self.api_key = api_key
        self.timeout = timeout

    def _request(self, method: str, path: str, request_id: str, *, payload=None, key=None, version=None) -> dict:
        headers = {"Authorization": f"Bearer {self.api_key}", "Accept": "application/json", "X-Request-Id": request_id}
        if key is not None:
            headers["Idempotency-Key"] = key
        if version is not None:
            headers["If-Match"] = f'"{version}"'
        for attempt in range(2):
            try:
                response = self.http.request(
                    method, self.base + path, headers=headers, json=payload,
                    timeout_seconds=self.timeout, retries=0,
                )
                break
            except RetryExhaustedError as exc:
                if attempt:
                    raise TemuflowError(502, "TEMUFLOW_TRANSPORT_ERROR") from exc
            except httpx.HTTPError as exc:
                raise TemuflowError(502, "TEMUFLOW_TRANSPORT_ERROR") from exc
        try:
            data = response.json()
        except ValueError:
            data = None
        if response.status_code not in ({200, 202} if method == "POST" else {200}):
            data = data if isinstance(data, dict) else {}
            errors = data.get("errors")
            fields = [
                {"field": part["field"], "code": _safe_code(part.get("code"), "UNRECOGNIZED")}
                for part in errors[:50] if isinstance(part, dict) and isinstance(part.get("field"), str)
                and re.fullmatch(r"[A-Za-z0-9_.\[\]-]{1,180}", part["field"])
            ] if isinstance(errors, list) else []
            raise TemuflowError(response.status_code, _safe_code(data.get("error"), "TEMUFLOW_REQUEST_FAILED"), fields)
        if not isinstance(data, dict):
            raise TemuflowError(502, "TEMUFLOW_INVALID_RESPONSE")
        return data

    def product(self, product_id: str, request_id: str) -> dict:
        data = self._request("GET", f"/products/{quote(product_id, safe=':')}/", request_id)
        if (
            data.get("external_product_id") != product_id or type(data.get("version")) is not int
            or type(data.get("revision")) is not int or not isinstance(data.get("publication"), dict)
        ):
            raise TemuflowError(502, "TEMUFLOW_INVALID_PRODUCT")
        return data

    def submit(self, product_id: str, request_id: str, key: str, version: int, payload: dict) -> dict:
        if len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > 256 * 1024:
            raise TemuflowError(413, "BODY_TOO_LARGE")
        data = self._request(
            "POST", f"/products/{quote(product_id, safe=':')}/operations/", request_id,
            payload=payload, key=key, version=version,
        )
        if (
            data.get("external_product_id") != product_id or not isinstance(data.get("command_id"), str)
            or not data["command_id"] or data.get("revision") != payload["revision"]
            or type(data.get("version")) is not int
        ):
            raise TemuflowError(502, "TEMUFLOW_INVALID_ACCEPTANCE")
        return data

    def categories(self, request_id: str, category_id: str | None = None) -> dict:
        path = f"/categories/{category_id}/schema/" if category_id is not None else "/categories/"
        return self._request("GET", path, request_id)


_REAL_STAGE_ORIGIN = "https://temuflow.automatonsoft.de"
_REAL_STAGE_READ_PATH = re.compile(
    r"/(?:categories(?:/[0-9]{1,18}/schema)?|products/[A-Za-z0-9._-]{1,64}:kid:[1-9][0-9]{0,18})/"
)


_COMMAND_KEY_LOOKUP = "/commands/by-idempotency-key/"
_COMMAND_KEY = re.compile(r"[A-Za-z0-9._:-]{8,128}")
_REQUEST_FINGERPRINT = re.compile(r"[a-f0-9]{64}")
CommandStatus = Literal["RECEIVED", "ACCEPTED", "REJECTED", "CONTRACT_UNAVAILABLE"]
_COMMAND_STATUSES = ("RECEIVED", "ACCEPTED", "REJECTED", "CONTRACT_UNAVAILABLE")


@dataclass(frozen=True)
class CommandKeyReadback:
    command_id: UUID
    status: CommandStatus
    request_fingerprint: str = field(repr=False)


def operation_request_fingerprint(*, external_product_id: str, if_match: int | None, body: dict, record_only: bool = False) -> str:
    """Port of provider d1987b2 services.submit fingerprint; use the original JSON body."""
    if if_match is not None and (type(if_match) is not int or not 0 <= if_match <= 999_999_999):
        raise ValueError("If-Match must already be normalized")
    if not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", external_product_id):
        raise ValueError("Invalid external product ID")
    if not isinstance(body, dict) or not isinstance(body.get("operation"), str):
        raise ValueError("Missing operation in original request body")
    fingerprint_input = {"kind": body["operation"], "id": external_product_id, "if_match": if_match, "body": body}
    if record_only is True:
        fingerprint_input["record_only"] = True
    canonical = json.dumps(
        fingerprint_input,
        sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _verified_readback(data: dict, expected_fingerprint: str) -> CommandKeyReadback:
    if set(data) != {"command_id", "status", "request_fingerprint"}:
        raise TemuflowError(502, "TEMUFLOW_COMMAND_UNVERIFIED")
    command_id, status, fingerprint = data["command_id"], data["status"], data["request_fingerprint"]
    if (
        not isinstance(command_id, str) or status not in _COMMAND_STATUSES
        or not isinstance(fingerprint, str) or not _REQUEST_FINGERPRINT.fullmatch(fingerprint)
        or not hmac.compare_digest(fingerprint, expected_fingerprint)
    ):
        raise TemuflowError(502, "TEMUFLOW_COMMAND_UNVERIFIED")
    try:
        parsed = UUID(command_id)
    except ValueError:
        raise TemuflowError(502, "TEMUFLOW_COMMAND_UNVERIFIED") from None
    if str(parsed) != command_id:
        raise TemuflowError(502, "TEMUFLOW_COMMAND_UNVERIFIED")
    return CommandKeyReadback(parsed, cast(CommandStatus, status), fingerprint)


class RealStageTemuflowReadClient(TemuflowClient):
    """Unwired controlled real read transport; no operation submission or stock sync."""

    def __init__(self, *, enabled: bool, app_env: str, api_key: str, timeout: float):
        if enabled is not True or app_env != "stage":
            raise ValueError("TEMUFLOW real read requires explicit enable and APP_ENV=stage")
        if not re.fullmatch(r"[A-Za-z0-9._~+/-]{1,512}={0,2}", api_key) or not 0 < timeout <= 60:
            raise ValueError("TEMUFLOW real read requires a separate read credential and bounded timeout")
        self._configure(HttpClient(timeout, 0), _REAL_STAGE_ORIGIN, api_key, timeout)

    def _request(self, method: str, path: str, request_id: str, *, payload=None, key=None, version=None) -> dict:
        if method != "GET" or payload is not None or version is not None:
            raise TemuflowError(405, "TEMUFLOW_REAL_READ_ONLY")
        if path == _COMMAND_KEY_LOOKUP:
            if not isinstance(key, str) or not _COMMAND_KEY.fullmatch(key):
                raise TemuflowError(400, "TEMUFLOW_COMMAND_KEY_INVALID")
            try:
                return super()._request(method, path, request_id, key=key)
            except TemuflowError as exc:
                # Includes status 404. Hide raw response and underlying exception context.
                raise TemuflowError(exc.status, "TEMUFLOW_COMMAND_UNVERIFIED") from None
        if key is not None:
            raise TemuflowError(405, "TEMUFLOW_REAL_READ_ONLY")
        if path != CAPABILITY_PATH and not _REAL_STAGE_READ_PATH.fullmatch(path):
            raise TemuflowError(400, "TEMUFLOW_REAL_READ_PATH_NOT_ALLOWED")
        return super()._request(method, path, request_id)

    def automatic_intake_capability(
        self, request_id: str, *, expected: ExpectedAutomaticIntakeBinding,
    ) -> AutomaticIntakeCapability:
        """Read and verify the pinned provider contract; version 1.3 never opens the send gate."""
        try:
            expected.require_enabled()
            data = self._request("GET", CAPABILITY_PATH, request_id)
            return decode_automatic_intake_capability(data, expected=expected)
        except CapabilityUnverified as exc:
            raise TemuflowError(503, str(exc)) from None
        except TemuflowError:
            raise TemuflowError(503, "TEMUFLOW_CAPABILITY_UNVERIFIED") from None

    def command_by_idempotency_key(
        self, idempotency_key: str, request_id: str, *, expected_fingerprint: str,
    ) -> CommandKeyReadback:
        """Only return positively correlated command evidence; never authorize resubmission."""
        if not isinstance(expected_fingerprint, str) or not _REQUEST_FINGERPRINT.fullmatch(expected_fingerprint):
            raise TemuflowError(400, "TEMUFLOW_COMMAND_FINGERPRINT_INVALID")
        if not isinstance(request_id, str) or not _COMMAND_KEY.fullmatch(request_id) or request_id == idempotency_key:
            raise TemuflowError(400, "TEMUFLOW_COMMAND_REQUEST_ID_INVALID")
        data = self._request("GET", _COMMAND_KEY_LOOKUP, request_id, key=idempotency_key)
        return _verified_readback(data, expected_fingerprint)

    def close(self) -> None:
        self.http.close()
