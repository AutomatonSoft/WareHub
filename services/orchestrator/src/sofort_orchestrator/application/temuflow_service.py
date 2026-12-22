from __future__ import annotations

import re
from uuid import uuid4

from ..domain.temuflow import TemuflowDraft, operation_payload, product_identity, publication_status, valid_available_quantity, valid_gtin
from ..infra.http_client import HttpClient, RetryExhaustedError
from ..infra.temuflow_client import TemuflowClient, TemuflowError


class TemuflowService:
    def __init__(self, *, client: TemuflowClient, http: HttpClient, database_url: str, database_token: str, namespace: str):
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", namespace) or namespace == "wh-prod" or not database_token:
            raise ValueError("TEMUFLOW mock requires a non-production namespace and an internal inventory token")
        self.client = client
        self.http = http
        self.database_url = database_url
        self.database_token = database_token
        self.namespace = namespace

    def inventory(self, kid_id: int) -> dict:
        try:
            response = self.http.request(
                "GET", f"{self.database_url}/api/v1/kids/{kid_id}/temuflow-inventory/",
                headers={"X-WareHub-Service-Token": self.database_token},
                timeout_seconds=5, retries=0,
            )
            if response.status_code == 404:
                raise TemuflowError(404, "WAREHUB_KID_NOT_FOUND")
            if response.status_code != 200:
                raise TemuflowError(502, "WAREHUB_INVENTORY_UNAVAILABLE")
            inventory = response.json()
        except (RetryExhaustedError, ValueError) as exc:
            raise TemuflowError(502, "WAREHUB_INVENTORY_UNAVAILABLE") from exc
        if not isinstance(inventory, dict) or inventory.get("kid_id") != kid_id:
            raise TemuflowError(502, "WAREHUB_INVENTORY_INVALID")
        return inventory

    def execute(self, *, kid_id: int, ean: str, draft: TemuflowDraft, job_id: str) -> dict:
        product_id = product_identity(self.namespace, kid_id)
        inventory = self.inventory(kid_id)
        availability = inventory.get("available_quantity")
        if draft.operation in {"create", "set_stock"} and not valid_available_quantity(availability):
            field = "product.variants[0].available_quantity" if draft.operation == "create" else "available_quantity"
            code = "REQUIRED" if availability is None else "INVALID_QUANTITY"
            raise TemuflowError(422, "VALIDATION_FAILED", [{"field": field, "code": code}])
        if draft.operation == "create":
            if not valid_gtin(ean) or not any(
                valid_gtin(candidate) and candidate.zfill(14) == ean.zfill(14)
                for candidate in inventory.get("eans", [])
            ):
                raise TemuflowError(422, "WAREHUB_EAN_NOT_LINKED")
            version, revision = 0, 1
        else:
            product = self.client.product(product_id, job_id)
            if publication_status(product)["state"] == "manual_review":
                raise TemuflowError(409, "TEMUFLOW_MANUAL_REVIEW_REQUIRED")
            version, revision = product["version"], product["revision"] + 1
            if not 1 <= revision < 2**62:
                raise TemuflowError(502, "TEMUFLOW_INVALID_REVISION")
        payload = operation_payload(draft, product_id=product_id, revision=revision, ean=ean, availability=availability)
        accepted = self.client.submit(product_id, job_id, job_id, version, payload)
        return {
            "publication_state": "accepted_not_published",
            "temuflow_operation": draft.operation,
            "command_id": accepted["command_id"],
            "external_product_id": product_id,
            "version": accepted["version"],
            "revision": accepted["revision"],
            "temu_apply": (accepted.get("temu_apply") or {}).get("state"),
        }

    def status(self, kid_id: int) -> dict:
        product = self.client.product(product_identity(self.namespace, kid_id), str(uuid4()))
        return publication_status(product)
