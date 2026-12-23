"""Validate the actual 12145 required-property projection, without transport or DB."""
import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.sofort_orchestrator.infra.temuflow_catalog import CatalogUnavailable, Tree, _validate_tree


def payload():
    # Exact required property subset from the observed template. Refresh only the
    # test timestamp to keep this offline validation usable after the real expiry.
    schema = json.loads((Path(__file__).parent / "fixtures/temu_12145_observed_required.json").read_text())
    now = datetime.now(timezone.utc).isoformat()
    schema["observed_at"] = now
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
                                      "unknown_vid", "bad_parent", "duplicate_required_label", "required_type"])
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
        schema["observed_at"] = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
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
    with pytest.raises((CatalogUnavailable, ValidationError)):
        verify(data)
