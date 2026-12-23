"""Actual observed taxonomy and pure held-test pin/authoring checks; no provider or allocation."""
import copy
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from src.sofort_orchestrator.application import temuflow_held_test_only as held
from src.sofort_orchestrator.infra import temuflow_catalog
from src.sofort_orchestrator.infra.temuflow_frozen_submission import _freeze

OBSERVED = datetime.fromisoformat("2026-12-23T06:07:14.871616+00:00")


class ReceiptClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return OBSERVED.astimezone(tz) if tz else OBSERVED.replace(tzinfo=None)


def saved():
    # Owner-confirmed values used in a pure contract test, not a live rev5 export.
    return {"title": "Medusa Säule", "description": "Test internal only", "category_id": "12145",
            "gross": "419.00", "vat": "19.00", "country": "DE", "length": "270", "width": "270",
            "height": "850", "weight": "30000", "variation_name": "Farbe", "variation_value": "Grau",
            "handling": "3", "min": "8", "max": "10", "handling_type": "business",
            "transit_type": "calendar", "photos": [
                "https://mediawarehub.veloxdesk.com/warehub/stage/images/jv_20261223053032_e230377c02.jpg"],
            "attribute_values": {"1764971": "Use Without Electricity"}}


def pin(data):
    draft = held.typed_saved_draft(data)
    return {"intent": "PERMANENT_HELD_TEST_ONLY", "permanent_reservation": True,
            "actor_id": "12345678-1234-4123-8123-123456789abc", "kid": 4510,
            "source_ean": held.SOURCE_EAN, "revision": 5, "seller": "seller-jv", "source": "warehub",
            "namespace": "wh-stage", "account": "JV", "category_id": "12145", "available_quantity": 1,
            "pool_id": 99, "target_ean": "1234567890128",  # syntax-only, never allocated or sent
            "saved_draft_sha256": held.digest(_freeze(data)),
            "typed_draft_sha256": held.digest(_freeze(draft.model_dump(exclude_unset=True))),
            "photo_url_sha256": held.digest(data["photos"][0].encode()),
            "photo_content_sha256": "ddb105d680fb96e10f52b072c1745214538ad7ad54ce7029564eb9a5705745bd",  # earlier exact test media, no access here
            "observed_version": held._OBSERVED_VERSION, "observed_projection_sha256": held._OBSERVED_PROJECTION_SHA256,
            "rules_receipt_sha256": held.RULES_RECEIPT, "valid_from": OBSERVED.isoformat(),
            "valid_until": (OBSERVED + timedelta(minutes=30)).isoformat()}


def verify_pin(p, now=OBSERVED):
    raw = _freeze(p)
    return held.parse_pin(raw.decode(), held.digest(raw), now=now)


def category():
    artifact = json.loads((Path(__file__).parent / "fixtures/temu_12145_observed_template.json").read_text())
    return {"category_id": "12145", "name": "Display Pedestals", "parent_id": "12142",
            "selectable": False, "draft_selectable": True, "schema_version": None, "observed_schema": artifact}


def test_exact_typed_saved_draft_and_observed_graph(monkeypatch):
    monkeypatch.setattr(temuflow_catalog, "datetime", ReceiptClock)
    data = saved()
    p = verify_pin(pin(data))
    draft = held.bound_draft(p, 5, data)
    assert draft.source_price.amount_minor == 41900 and draft.source_price.vat_rate_bps == 1900
    assert draft.packages[0].weight_g == 30000 and draft.fulfillment.availability_type == "in_stock"
    assert draft.images == data["photos"] and draft.category_id == "12145"
    held.verify_observed(category(), draft)
    for change in ({"weight": "31000"}, {"photos": ["https://other.invalid/a.jpg"]},
                   {"attribute_values": {"1764971": "Plug Powered"}}):
        with pytest.raises(ValueError):
            held.bound_draft(p, 5, data | change)
    with pytest.raises(ValueError):
        held.bound_draft(p, 6, data)
    held.verify_observed(category(), draft)  # no publisher path exists
    for bad in (category() | {"selectable": True, "schema_version": "a" * 16},
                category() | {"category_id": "12146"}):
        with pytest.raises((ValueError, temuflow_catalog.CatalogUnavailable)):
            held.verify_observed(bad, draft)
    tamper = copy.deepcopy(category())
    tamper["observed_schema"]["attributes"][0]["name"] = "Other"
    with pytest.raises(temuflow_catalog.CatalogUnavailable):
        held.verify_observed(tamper, draft)


@pytest.mark.parametrize("changed", [
    {"permanent_reservation": False}, {"kid": 4511}, {"revision": 6}, {"available_quantity": True},
    {"available_quantity": 2}, {"source_ean": "1234567890128"}, {"source": "aftercool"},
    {"category_id": "12146"}, {"observed_version": "a" * 64}, {"rules_receipt_sha256": "a" * 64},
    {"target_ean": held.SOURCE_EAN}, {"pool_id": True}, {"intent": "PUBLISH"}, {"valid_until": (OBSERVED + timedelta(hours=2)).isoformat()},
])
def test_wrong_scope_pin_rejected(changed):
    with pytest.raises(ValueError):
        verify_pin(pin(saved()) | changed)


def test_expired_or_digest_drift_rejected():
    p = pin(saved())
    with pytest.raises(ValueError):
        verify_pin(p, OBSERVED + timedelta(hours=1))
    with pytest.raises(ValueError):
        held.parse_pin(_freeze(p).decode(), "a" * 64, now=OBSERVED)


def test_marker_spent_forever(tmp_path):
    path = tmp_path / "held-test-admitted"
    held.reserve_once(path, "a" * 64)
    assert path.read_text() == "a" * 64 + "\n"
    assert path.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        held.reserve_once(path, "b" * 64)
    assert path.read_text() == "a" * 64 + "\n"


def test_command_default_off_no_arguments():
    result = subprocess.run([sys.executable, "-B", "-m",
        "src.sofort_orchestrator.application.temuflow_held_test_only"],
        env={"PATH": os.environ.get("PATH", ""), "APP_ENV": "stage", "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True, text=True)
    assert result.returncode != 0 and "Permanent Stage held test is disabled" in result.stderr
