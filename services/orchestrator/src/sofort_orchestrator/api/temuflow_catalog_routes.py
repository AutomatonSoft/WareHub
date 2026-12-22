"""Read-only Stage category gateway, independent of TEMU intake and sending."""
from __future__ import annotations

import os
import re

from fastapi import APIRouter, HTTPException, Request, Response

from ..infra.http_client import HttpClient
from ..infra.settings import private_setting_file, settings
from ..infra.temuflow_catalog import CatalogUnavailable, read_catalog
from ..infra.temuflow_warehub_identity import IdentityUnavailable, revalidate_stage_actor

router = APIRouter()


def _catalog(request: Request, response: Response, category_id: str | None = None):
    response.headers["Cache-Control"] = "no-store"
    if settings.app_env != "stage" or os.getenv("TEMUFLOW_CATALOG_READ_ENABLED") != "1":
        raise HTTPException(503, "TEMUFLOW_CATEGORY_CATALOG_DISABLED", headers={"Cache-Control": "no-store"})
    if request.url.query or category_id is not None and not re.fullmatch(r"[1-9][0-9]{0,18}", category_id):
        raise HTTPException(422, "TEMUFLOW_CATEGORY_INVALID", headers={"Cache-Control": "no-store"})
    auth = request.headers.getlist("authorization")
    if len(auth) != 1:
        raise HTTPException(401, "WAREHUB_AUTHORIZATION_REQUIRED", headers={"Cache-Control": "no-store"})
    client = HttpClient(4, 0)
    try:
        revalidate_stage_actor(client, auth[0], app_env=settings.app_env)
    except PermissionError:
        raise HTTPException(401, "WAREHUB_AUTHORIZATION_REQUIRED", headers={"Cache-Control": "no-store"}) from None
    except IdentityUnavailable:
        raise HTTPException(503, "WAREHUB_IDENTITY_UNAVAILABLE", headers={"Cache-Control": "no-store"}) from None
    finally:
        client.close()
    key = private_setting_file("TEMUFLOW_CATALOG_KEY_FILE", limit=515)
    seller_id = os.getenv("TEMUFLOW_CATALOG_JV_SELLER_ID", "")
    try:
        return read_catalog(key=key, seller_id=seller_id, category_id=category_id)
    except CatalogUnavailable:
        raise HTTPException(503, "TEMUFLOW_CATEGORY_CATALOG_UNAVAILABLE", headers={"Cache-Control": "no-store"}) from None


@router.get("/api/v1/orchestrator/temuflow/catalog/categories", include_in_schema=False)
def category_tree(request: Request, response: Response):
    return _catalog(request, response)


@router.get("/api/v1/orchestrator/temuflow/catalog/categories/{category_id}/schema", include_in_schema=False)
def category_schema(category_id: str, request: Request, response: Response):
    return _catalog(request, response, category_id)
