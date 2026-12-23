"""Stage-only local pending-intent route; no route to TEMUFLOW is used here."""
from __future__ import annotations

import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import Field

from ..application.temuflow_intake_entitlement import allows_jv_intake
from ..application.temuflow_pending_admission import PendingIntakeAdmission, PendingIntakePolicy
from ..domain.temuflow import ContractModel, SplitFulfillment, TemuflowDraft, stock_only_warehub_intake, valid_gtin
from ..infra.temuflow_frozen_submission import PendingFrozenConflict
from ..infra.http_client import HttpClient, RetryExhaustedError
from ..infra.settings import private_setting_file, settings
from ..infra.temuflow_catalog import CatalogUnavailable, CategoryDraftInvalid, assert_current_category_draft, read_catalog
from ..infra.temuflow_warehub_identity import IdentityUnavailable, revalidate_stage_actor


router = APIRouter()
_INVENTORY_ROOT = "http://services:8000/api/v1/kids"
_CONFIG_VALUE = re.compile(r"[A-Za-z0-9._-]{1,64}")


class PendingBody(ContractModel):
    ean: str = Field(min_length=8, max_length=14)
    draft: TemuflowDraft


def _read_configured_policy(*, allow_disabled: bool = False) -> PendingIntakePolicy:
    if settings.app_env != "stage" or (not allow_disabled and not settings.temuflow_pending_enabled):
        raise HTTPException(503, "TEMUFLOW_PENDING_DISABLED")
    if (not all(_CONFIG_VALUE.fullmatch(value) for value in (
        settings.temuflow_pending_policy_id, settings.temuflow_pending_seller,
        settings.temuflow_pending_source, settings.temuflow_pending_namespace,
    )) or not settings.service_auth_token or not settings.temuflow_pending_store_path):
        raise HTTPException(503, "TEMUFLOW_PENDING_UNAVAILABLE")
    return PendingIntakePolicy(
        settings.temuflow_pending_policy_id, settings.temuflow_pending_seller, settings.temuflow_pending_source,
        settings.temuflow_pending_namespace, "JV", "stage", settings.temuflow_pending_enabled,
    )


def _open_existing_store(path: Path, *, read_only: bool = False) -> sqlite3.Connection:
    if not path.is_absolute() or path.is_symlink() or not path.is_file():
        raise ValueError("Private pending store unavailable")
    folder, file = path.parent.stat(), path.stat()
    if (file.st_uid != os.geteuid() or folder.st_uid != os.geteuid() or file.st_nlink != 1
            or folder.st_mode & 0o077 or file.st_mode & 0o077):
        raise ValueError("Private pending store unavailable")
    connection = sqlite3.connect(path.resolve().as_uri() + ("?mode=ro" if read_only else "?mode=rw"), uri=True)
    try:
        if not read_only:
            connection.execute("PRAGMA synchronous=FULL")
    except sqlite3.Error:
        connection.close()
        raise
    return connection


def _inventory(http: HttpClient, kid: int) -> dict:
    try:
        reply = http.request(
            "GET", f"{_INVENTORY_ROOT}/{kid}/temuflow-inventory-snapshot/",
            headers={"X-WareHub-Service-Token": settings.service_auth_token}, timeout_seconds=4, retries=0,
        )
        if reply.status_code == 404:
            raise HTTPException(404, "WAREHUB_KID_NOT_FOUND")
        if reply.status_code != 200:
            raise IdentityUnavailable
        data = reply.json()
        if not isinstance(data, dict):
            raise IdentityUnavailable
        return data
    except (httpx.HTTPError, RetryExhaustedError, ValueError):
        raise IdentityUnavailable from None


@router.post("/api/v1/orchestrator/temuflow/{kid_id}/pending-intake", include_in_schema=False)
def submit_local_pending_intent(kid_id: int, body: PendingBody, request: Request, response: Response):
    if settings.temuflow_v16_kid_id == str(kid_id):
        raise HTTPException(409, "TEMUFLOW_V16_REQUIRED_FOR_PINNED_KID")
    policy = _read_configured_policy()
    if settings.temuflow_v16_kid_id:
        raise HTTPException(503, "TEMUFLOW_V16_REQUIRED")
    if not isinstance(body.draft.fulfillment, SplitFulfillment):
        raise HTTPException(422, "TEMUFLOW_SPLIT_FULFILLMENT_REQUIRED")
    http = HttpClient(4, 0)
    try:
        try:
            authorizations = request.headers.getlist("authorization")
            if len(authorizations) != 1:
                raise PermissionError
            actor = revalidate_stage_actor(http, authorizations[0], app_env=policy.app_env)
        except PermissionError:
            raise HTTPException(401, "WAREHUB_AUTHORIZATION_REQUIRED") from None
        admission = PendingIntakeAdmission(policy=policy, read_authoritative_inventory=lambda kid: _inventory(http, kid))
        try:
            conn = _open_existing_store(Path(settings.temuflow_pending_store_path))
        except (OSError, ValueError, sqlite3.Error):
            raise HTTPException(503, "TEMUFLOW_PENDING_UNAVAILABLE") from None
        with closing(conn):
            try:
                pending = admission.admit(conn, actor=actor, kid=kid_id, selected_ean=body.ean,
                                          draft_input=body.draft.model_dump(exclude_unset=True))
            except PermissionError:
                raise HTTPException(403, "TEMUFLOW_INTAKE_NOT_AUTHORIZED") from None
            except ValueError:
                raise HTTPException(422, "TEMUFLOW_PENDING_INPUT_INVALID") from None
        response.headers["Cache-Control"] = "no-store"
        return {"local_source_revision": pending.source_revision}
    except (IdentityUnavailable, sqlite3.Error):
        raise HTTPException(503, "TEMUFLOW_PENDING_UNAVAILABLE") from None
    finally:
        http.close()


class PendingV16Body(ContractModel):
    source_ean: str = Field(pattern=r"^[0-9]{13}$")
    category_schema_version: str = Field(pattern=r"^[a-f0-9]{16}$")
    draft: TemuflowDraft


def allocated_inventory(http: HttpClient, kid: int, *, source_ean: str | None = None,
                        expected_quantity: int | None = None, expected_pool_id: int | None = None,
                        expected_target_ean: str | None = None) -> dict:
    url = f"http://services:8000/internal/temuflow/jv/kids/{kid}/allocated-inventory/"
    headers = {"X-WareHub-Service-Token": settings.service_auth_token,
               "X-WareHub-TEMUFlow-Eligibility-Token": settings.temuflow_jv_eligibility_token,
               "Accept": "application/json"}
    guarded = any(value is not None for value in (expected_quantity, expected_pool_id, expected_target_ean))
    if guarded and (kid != 4510 or source_ean != "4062292005305" or type(expected_quantity) is not int
            or expected_quantity != 1 or type(expected_pool_id) is not int or not 0 < expected_pool_id < 2**63
            or type(expected_target_ean) is not str or not re.fullmatch(r"[0-9]{13}", expected_target_ean)
            or not valid_gtin(expected_target_ean) or expected_target_ean == source_ean):
        raise IdentityUnavailable
    body = {"source_ean": source_ean}
    if guarded:
        body.update(expected_quantity=expected_quantity, expected_pool_id=expected_pool_id,
                    expected_target_ean=expected_target_ean)
    try:
        response = http.request("GET" if source_ean is None else "POST", url, headers=headers,
                                **({"json": body} if source_ean is not None else {}),
                                timeout_seconds=5, retries=0)
        if (response.status_code != 200 or response.headers.get("cache-control") != "no-store"
                or response.headers.get("content-type", "").partition(";")[0] != "application/json"):
            raise IdentityUnavailable
        data = response.json()
        if not isinstance(data, dict) or data.get("schema") != "warehub-temu-inventory-v2":
            raise IdentityUnavailable
        return data
    except (httpx.HTTPError, RetryExhaustedError, ValueError):
        raise IdentityUnavailable from None


def _pending_exists(conn: sqlite3.Connection, seller: str, kid: int) -> bool:
    # The API writes the frozen submission before the worker claims the
    # system journal. Either source independently closes this one-shot slot.
    return conn.execute(
        "SELECT 1 FROM temuflow_system_intake WHERE seller=? AND kid=? "
        "UNION ALL SELECT 1 FROM temuflow_frozen_submission WHERE seller=? AND kid=? LIMIT 1",
        (seller, kid, seller, kid),
    ).fetchone() is not None


def _authoritative_allocation_eligible(http: HttpClient, kid: int, source_ean: str) -> bool:
    response = http.request(
        "GET", f"http://services:8000/internal/temuflow/jv/kids/{kid}/allocation-eligibility/",
        headers={"X-WareHub-Service-Token": settings.service_auth_token,
                 "X-WareHub-TEMUFlow-Eligibility-Token": settings.temuflow_jv_eligibility_token,
                 "Accept": "application/json"},
        params={"source_ean": source_ean}, timeout_seconds=5, retries=0,
    )
    if (response.status_code != 200 or response.headers.get("cache-control") != "no-store"
            or response.headers.get("content-type", "").partition(";")[0] != "application/json"):
        return False
    data = response.json()
    return isinstance(data, dict) and data == {"eligible": True} and data["eligible"] is True


@router.get("/api/v1/orchestrator/temuflow/{kid_id}/pending-eligibility-v1-6", include_in_schema=False)
def pending_v16_eligibility(kid_id: int, source_ean: str, request: Request, response: Response):
    """Readiness for the exact pinned slot, free or verified allocated; cannot allocate."""
    response.headers["Cache-Control"] = "no-store"
    if (not settings.temuflow_jv_eligibility_token or not 0 < kid_id < 2**63
            or settings.temuflow_v16_kid_id != str(kid_id)
            or not re.fullmatch(r"[0-9]{13}", source_ean) or not valid_gtin(source_ean)):
        return {"eligible": False}
    http = HttpClient(5, 0)
    try:
        policy = _read_configured_policy()
        headers = request.headers.getlist("authorization")
        if len(headers) != 1:
            return {"eligible": False}
        actor = revalidate_stage_actor(http, headers[0], app_env=policy.app_env)
        if not allows_jv_intake(actor, seller=policy.seller, source=policy.source, account=policy.account):
            return {"eligible": False}
        with closing(_open_existing_store(Path(settings.temuflow_pending_store_path), read_only=True)) as conn:
            if _pending_exists(conn, policy.seller, kid_id):
                return {"eligible": False}
        return {"eligible": _authoritative_allocation_eligible(http, kid_id, source_ean)}
    except (HTTPException, PermissionError, IdentityUnavailable, sqlite3.Error, OSError, ValueError,
            httpx.HTTPError, RetryExhaustedError):
        return {"eligible": False}
    finally:
        http.close()


@router.post("/api/v1/orchestrator/temuflow/{kid_id}/pending-intake-v1-6", include_in_schema=False)
def submit_allocated_pending_intent(kid_id: int, body: PendingV16Body, request: Request, response: Response):
    policy = _read_configured_policy()
    if (not settings.temuflow_jv_eligibility_token or type(kid_id) is not int or not 0 < kid_id < 2**63
            or settings.temuflow_v16_kid_id != str(kid_id)):
        raise HTTPException(503, "TEMUFLOW_V16_KID_NOT_ENABLED")
    try:
        draft = stock_only_warehub_intake(body.draft)
    except ValueError:
        raise HTTPException(422, "TEMUFLOW_PENDING_INPUT_INVALID") from None
    if (draft.operation != "create" or not isinstance(draft.fulfillment, SplitFulfillment)
            or not all((draft.source_price, draft.category_id, draft.images, draft.description, draft.packages,
                        draft.country_of_origin, draft.variations)) or not valid_gtin(body.source_ean)):
        raise HTTPException(422, "TEMUFLOW_V16_DRAFT_INCOMPLETE")
    http = HttpClient(5, 0)
    try:
        authorizations = request.headers.getlist("authorization")
        if len(authorizations) != 1:
            raise PermissionError
        actor = revalidate_stage_actor(http, authorizations[0], app_env=policy.app_env)
        if not allows_jv_intake(actor, seller=policy.seller, source=policy.source, account=policy.account):
            raise PermissionError
        # Separate read credentials never pass to TEMU or reach the worker.
        # The approved operator binds the provider seller FK to the local policy seller alias.
        if (os.getenv("TEMUFLOW_CATALOG_READ_ENABLED") != "1"
                or os.getenv("TEMUFLOW_CATALOG_JV_POLICY_SELLER") != policy.seller):
            raise HTTPException(503, "TEMUFLOW_CATEGORY_CATALOG_UNAVAILABLE")
        try:
            schema = read_catalog(
                key=private_setting_file("TEMUFLOW_CATALOG_KEY_FILE", limit=515),
                seller_id=os.getenv("TEMUFLOW_CATALOG_JV_SELLER_ID", ""),
                category_id=draft.category_id,
            )
            assert_current_category_draft(schema, draft, body.category_schema_version)
        except CatalogUnavailable:
            raise HTTPException(503, "TEMUFLOW_CATEGORY_CATALOG_UNAVAILABLE") from None
        except CategoryDraftInvalid as exc:
            raise HTTPException(422, str(exc)) from None
        # Recheck the private exact one-item pin without writes independently
        # of the browser preflight. Allocation itself rechecks again in-lock.
        try:
            if not _authoritative_allocation_eligible(http, kid_id, body.source_ean):
                raise HTTPException(409, "TEMUFLOW_ALLOCATION_NOT_ELIGIBLE")
        except (httpx.HTTPError, RetryExhaustedError, ValueError):
            raise HTTPException(503, "TEMUFLOW_PENDING_UNAVAILABLE") from None
        # Pending admission checks the verified employee/policy before the private alloc callback.
        snapshot = {}
        def read_allocated(kid: int) -> dict:
            snapshot.update(allocated_inventory(http, kid, source_ean=body.source_ean))
            return snapshot

        admission = PendingIntakeAdmission(policy=policy, read_authoritative_inventory=read_allocated)
        try:
            conn = _open_existing_store(Path(settings.temuflow_pending_store_path))
        except (OSError, ValueError, sqlite3.Error):
            raise HTTPException(503, "TEMUFLOW_PENDING_UNAVAILABLE") from None
        with closing(conn):
            if _pending_exists(conn, policy.seller, kid_id):
                raise HTTPException(409, "TEMUFLOW_INTAKE_ALREADY_CLAIMED")
            pending = admission.admit(conn, actor=actor, kid=kid_id, selected_ean=body.source_ean,
                                      draft_input=draft.model_dump(exclude_unset=True))
        response.headers["Cache-Control"] = "no-store"
        return {"local_source_revision": pending.source_revision, "temu_ean": snapshot["allocation"]["temu_ean"]}
    except PermissionError:
        raise HTTPException(403, "TEMUFLOW_INTAKE_NOT_AUTHORIZED") from None
    except PendingFrozenConflict:
        raise HTTPException(409, "TEMUFLOW_INTAKE_ALREADY_CLAIMED") from None
    except ValueError:
        raise HTTPException(422, "TEMUFLOW_PENDING_INPUT_INVALID") from None
    except (IdentityUnavailable, sqlite3.Error):
        raise HTTPException(503, "TEMUFLOW_PENDING_UNAVAILABLE") from None
    finally:
        http.close()
