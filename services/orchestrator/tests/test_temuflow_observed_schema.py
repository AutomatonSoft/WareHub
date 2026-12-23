"""Validate the complete actual 12145 projection, without transport or DB."""
import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.sofort_orchestrator.infra import temuflow_catalog
from src.sofort_orchestrator.infra.temuflow_catalog import CatalogUnavailable, Tree, _validate_tree


OBSERVED = datetime.fromisoformat("2026-12-23T06:07:14.871616+00:00")


class ReceiptClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return OBSERVED.astimezone(tz) if tz is not None else OBSERVED.replace(tzinfo=None)


@pytest.fixture(autouse=True)
def receipt_clock(monkeypatch):
    # Keep the original immutable receipt bytes and evaluate at the real observation.
    monkeypatch.setattr(temuflow_catalog, "datetime", ReceiptClock)


def payload():
    schema = json.loads((Path(__file__).parent / "fixtures/temu_12145_observed_template.json").read_text())
    now = OBSERVED.isoformat()
    return {"seller_id": "1", "tree": "AVAILABLE", "tree_reason": None, "observed_at": now, "categories": [
        {"category_id": "12142", "name": "Display Stands", "parent_id": None,
         "selectable": False, "schema_version": None},
        {"category_id": "12145", "name": "Display Pedestals", "parent_id": "12142",
         "selectable": False, "schema_version": None, "draft_selectable": True, "observed_schema": schema},
    ]}


def verify(data):
    tree = Tree.model_validate(data)
    _validate_tree(tree)
    return tree.model_dump(exclude_unset=True)


def test_observed_schema_remains_draft_only_and_round_trips():
    data = payload()
    assert verify(data) == data
    old = copy.deepcopy(data)
    del old["categories"][-1]["observed_schema"]
    assert verify(old) == old


@pytest.mark.parametrize("mutation", ["wrong_leaf", "verified", "no_draft", "expired", "version",
                                      "unknown_vid", "bad_parent", "duplicate_required_label", "required_type",
                                      "same_version_parent_tamper", "missing_optional", "changed_label",
                                      "changed_metadata", "changed_time"])
def test_observed_schema_invalid_is_rejected(mutation):
    data = payload()
    row = data["categories"][-1]
    schema = row["observed_schema"]
    props = {attr["template_pid"]: attr for attr in schema["attributes"]}
    if mutation == "wrong_leaf":
        row["category_id"] = "12146"
    elif mutation == "verified":
        row.update(selectable=True, schema_version="a" * 16)
    elif mutation == "no_draft":
        row["draft_selectable"] = False
    elif mutation == "expired":
        schema["observed_at"] = (OBSERVED - timedelta(days=8)).isoformat()
    elif mutation == "version":
        schema["observed_version"] = "1" * 64
    elif mutation == "unknown_vid":
        props["1764976"]["options"][0]["parent_vids"] = ["1"]
    elif mutation == "bad_parent":
        props["1764976"]["parent_template_pid"] = "1764976"
    elif mutation == "duplicate_required_label":
        props["1764971"]["options"][1]["label"] = props["1764971"]["options"][0]["label"]
    elif mutation == "required_type":
        props["1764971"]["required"] = "true"
    elif mutation == "same_version_parent_tamper":
        for option in props["1764976"]["options"]:
            option["parent_vids"].append("36627")
        props["1764976"]["parent_conditions"][0]["parent_vids"].append("36627")
    elif mutation == "missing_optional":
        schema["attributes"] = [attr for attr in schema["attributes"] if attr["required"]]
    elif mutation == "changed_label":
        props["1764971"]["options"][0]["label"] = "Different choice"
    elif mutation == "changed_metadata":
        schema["category_echo"] = True
    elif mutation == "changed_time":
        schema["observed_at"] = (OBSERVED - timedelta(seconds=1)).isoformat()
    with pytest.raises((CatalogUnavailable, ValidationError)):
        verify(data)


def test_exact_projection_still_expires(monkeypatch):
    class FutureClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return (OBSERVED + timedelta(days=8)).astimezone(tz)
    monkeypatch.setattr(temuflow_catalog, "datetime", FutureClock)
    data = payload()
    data["observed_at"] = (OBSERVED + timedelta(days=8)).isoformat()
    with pytest.raises(CatalogUnavailable):
        verify(data)
