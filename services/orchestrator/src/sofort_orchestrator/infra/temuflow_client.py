from __future__ import annotations

import json
import re
from urllib.parse import quote, urlsplit

import httpx

from .http_client import HttpClient, RetryExhaustedError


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


class RealStageTemuflowReadClient(TemuflowClient):
    """Unwired controlled real read transport; no operation submission or stock sync."""

    def __init__(self, *, enabled: bool, app_env: str, api_key: str, timeout: float):
        if enabled is not True or app_env != "stage":
            raise ValueError("TEMUFLOW real read requires explicit enable and APP_ENV=stage")
        if not re.fullmatch(r"[A-Za-z0-9._~+/-]{1,512}={0,2}", api_key) or not 0 < timeout <= 60:
            raise ValueError("TEMUFLOW real read requires a separate read credential and bounded timeout")
        self._configure(HttpClient(timeout, 0), _REAL_STAGE_ORIGIN, api_key, timeout)

    def _request(self, method: str, path: str, request_id: str, *, payload=None, key=None, version=None) -> dict:
        if method != "GET" or any(value is not None for value in (payload, key, version)):
            raise TemuflowError(405, "TEMUFLOW_REAL_READ_ONLY")
        if not _REAL_STAGE_READ_PATH.fullmatch(path):
            raise TemuflowError(400, "TEMUFLOW_REAL_READ_PATH_NOT_ALLOWED")
        return super()._request(method, path, request_id)

    def close(self) -> None:
        self.http.close()
