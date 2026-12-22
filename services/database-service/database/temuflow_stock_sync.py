import logging
import os
from uuid import uuid4

import requests
from django.conf import settings
from django.db import transaction


logger = logging.getLogger(__name__)


def enqueue_temuflow_stock_after_commit(kid_id: int, changes: list[dict]) -> None:
    if not any(change.get("field") == "attributes.quantity" for change in changes):
        return
    origin = os.getenv("TEMUFLOW_STOCK_SYNC_ORCHESTRATOR_URL", "").strip().rstrip("/")
    if not origin:
        return
    token = getattr(settings, "ORCHESTRATOR_SERVICE_AUTH_TOKEN", "")
    if not token:
        logger.warning("TEMUFLOW_STOCK_QUEUE_TOKEN_MISSING kid_id=%s", kid_id)
        return
    event_id = str(uuid4())

    def enqueue() -> None:
        try:
            response = requests.post(
                f"{origin}/api/v1/orchestrator/temuflow/{kid_id}/stock-change",
                json={"event_id": event_id},
                headers={"X-WareHub-Service-Token": token},
                timeout=(1, 2),
                allow_redirects=False,
            )
            if response.status_code != 202:
                logger.warning("TEMUFLOW_STOCK_QUEUE_REJECTED kid_id=%s status=%s", kid_id, response.status_code)
        except requests.RequestException as exc:
            logger.warning("TEMUFLOW_STOCK_QUEUE_UNAVAILABLE kid_id=%s error_type=%s", kid_id, type(exc).__name__)

    transaction.on_commit(enqueue)
