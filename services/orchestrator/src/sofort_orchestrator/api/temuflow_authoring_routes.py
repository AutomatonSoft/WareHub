"""Stage editable local authoring only: no EAN allocation, intake, or transport."""
from __future__ import annotations

import os
import re
import sqlite3
from typing import Annotated
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import ConfigDict, Field, ValidationError, field_validator
from starlette.concurrency import run_in_threadpool

from ..domain.temuflow import ContractModel, valid_gtin
from ..infra.http_client import HttpClient, RetryExhaustedError
from ..infra.settings import settings
from ..infra.temuflow_authoring_store import DraftConflict, MAX_BYTES, STORE, load, save
from ..infra.temuflow_warehub_identity import IdentityUnavailable, revalidate_stage_actor

router = APIRouter()
Text = Annotated[str, Field(max_length=100)]
AttrKey = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,18}$")]
AttrValue = Annotated[str, Field(max_length=180)]
Photo = Annotated[str, Field(max_length=2000)]


class AuthoringDraft(ContractModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    title: str = Field(max_length=500)
    description: str = Field(max_length=20_000)
    category_id: str = Field(pattern=r"^$|^[1-9][0-9]{0,18}$")
    gross: Text
    vat: Text
    country: Text
    length: Text
    width: Text
    height: Text
    weight: Text
    variation_name: Text
    variation_value: Text
    handling: Text
    min: Text
    max: Text
    handling_type: str = Field(pattern=r"^$|^business$|^calendar$")
    transit_type: str = Field(pattern=r"^$|^business$|^calendar$")
    photos: list[Photo] = Field(max_length=50)
    attribute_values: dict[AttrKey, AttrValue] = Field(max_length=200)

    @field_validator("photos")
    @classmethod
    def photos_are_urls(cls, values):
        if len(set(values)) != len(values):
            raise ValueError("Duplicate photo")
        for value in values:
            url = urlsplit(value)
            if (url.scheme != "https" or not url.hostname or url.username or url.password
                    or url.fragment or any(character.isspace() for character in value)):
                raise ValueError("Invalid photo URL")
        return values


class DraftWrite(ContractModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    source_ean: str = Field(pattern=r"^[0-9]{13}$")
    expected_revision: int = Field(ge=0, le=10_000)
    draft: AuthoringDraft


def _error(code, detail):
    return HTTPException(code, detail, headers={"Cache-Control": "no-store"})


def _gate():
    if (settings.app_env != "stage" or os.getenv("TEMUFLOW_AUTHORING_DRAFT_ENABLED") != "1"
            or not settings.service_auth_token):
        raise _error(503, "TEMUFLOW_AUTHORING_DISABLED")


def _identity(request: Request, kid: int):
    _gate()
    if request.url.query or not 0 < kid < 2**63:
        raise _error(422, "TEMUFLOW_AUTHORING_INVALID")
    headers = request.headers.getlist("authorization")
    if len(headers) != 1:
        raise _error(401, "WAREHUB_AUTHORIZATION_REQUIRED")
    http = HttpClient(4, 0)
    try:
        actor = revalidate_stage_actor(http, headers[0], app_env=settings.app_env)
        result = http.request("GET", f"http://services:8000/internal/temuflow/jv/kids/{kid}/authoring-context/",
            headers={"X-WareHub-Service-Token": settings.service_auth_token, "Accept": "application/json"},
            timeout_seconds=4, retries=0)
        if result.status_code == 404:
            raise _error(404, "TEMUFLOW_AUTHORING_JV_KID_REQUIRED")
        if (result.status_code != 200 or result.headers.get("cache-control") != "no-store"
                or result.headers.get("content-type", "").partition(";")[0] != "application/json"):
            raise IdentityUnavailable
        row = result.json()
        if (type(row) is not dict or row.keys() != {"kid_id", "account", "source_ean"}
                or type(row["kid_id"]) is not int or row["kid_id"] != kid or row["account"] != "JV"
                or not isinstance(row["source_ean"], str) or not re.fullmatch(r"[0-9]{13}", row["source_ean"])
                or not valid_gtin(row["source_ean"])):
            raise _error(409, "TEMUFLOW_AUTHORING_SOURCE_NOT_VERIFIED")
        return str(actor.user_id), kid, row["source_ean"]
    except PermissionError:
        raise _error(401, "WAREHUB_AUTHORIZATION_REQUIRED") from None
    except (IdentityUnavailable, httpx.HTTPError, RetryExhaustedError, ValueError):
        raise _error(503, "TEMUFLOW_AUTHORING_UNAVAILABLE") from None
    finally:
        http.close()


def _read(request, kid):
    identity = _identity(request, kid)
    try:
        revision, payload = load(STORE, identity)
        draft = AuthoringDraft.model_validate(payload).model_dump() if payload is not None else None
    except (OSError, ValueError, sqlite3.Error):
        raise _error(503, "TEMUFLOW_AUTHORING_UNAVAILABLE") from None
    return JSONResponse({"source_ean": identity[2], "revision": revision, "draft": draft},
                        headers={"Cache-Control": "no-store"})


@router.get("/api/v1/orchestrator/temuflow/{kid}/authoring-draft", include_in_schema=False)
def read_draft(kid: int, request: Request):
    return _read(request, kid)


def _write(request, kid, data):
    identity = _identity(request, kid)
    if data.source_ean != identity[2]:
        raise _error(409, "TEMUFLOW_AUTHORING_SOURCE_CHANGED")
    try:
        revision = save(STORE, identity, data.expected_revision, data.draft.model_dump())
    except DraftConflict:
        raise _error(409, "TEMUFLOW_AUTHORING_REVISION_CONFLICT") from None
    except (OSError, ValueError, sqlite3.Error):
        raise _error(503, "TEMUFLOW_AUTHORING_UNAVAILABLE") from None
    return JSONResponse({"source_ean": identity[2], "revision": revision},
                        headers={"Cache-Control": "no-store"})


@router.put("/api/v1/orchestrator/temuflow/{kid}/authoring-draft", include_in_schema=False)
async def write_draft(kid: int, request: Request):
    _gate()
    if request.headers.get("content-type", "").partition(";")[0] != "application/json":
        raise _error(415, "TEMUFLOW_AUTHORING_INVALID")
    raw = bytearray()
    async for part in request.stream():
        if len(raw) + len(part) > MAX_BYTES:
            raise _error(413, "TEMUFLOW_AUTHORING_TOO_LARGE")
        raw.extend(part)
    try:
        data = DraftWrite.model_validate_json(bytes(raw))
    except ValidationError:
        raise _error(422, "TEMUFLOW_AUTHORING_INVALID") from None
    return await run_in_threadpool(_write, request, kid, data)
