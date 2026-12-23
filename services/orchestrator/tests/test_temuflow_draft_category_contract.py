"""Pure contract regression: no transport, provider, or persistent database."""
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from src.sofort_orchestrator.infra.temuflow_catalog import CatalogUnavailable, Tree, _validate_tree


def tree(*, draft=None, selectable=False, version=None, draft_parent=False):
    parent = {"category_id": "1", "name": "Parent", "parent_id": None,
              "selectable": False, "schema_version": None}
    if draft_parent:
        parent["draft_selectable"] = True
    leaf = {"category_id": "2", "name": "Leaf", "parent_id": "1",
            "selectable": selectable, "schema_version": version}
    if draft is not None:
        leaf["draft_selectable"] = draft
    return Tree.model_validate({"seller_id": "1", "tree": "AVAILABLE", "tree_reason": None,
        "observed_at": datetime.now(timezone.utc).isoformat(), "categories": [parent, leaf]})


def test_draft_category_is_not_verified():
    data = tree(draft=True)
    _validate_tree(data)
    leaf = data.model_dump(exclude_unset=True)["categories"][1]
    assert leaf["draft_selectable"] is True
    assert leaf["selectable"] is False and leaf["schema_version"] is None


def test_legacy_verified_category_omits_draft_flag():
    data = tree(selectable=True, version="a" * 16)
    _validate_tree(data)
    assert "draft_selectable" not in data.model_dump(exclude_unset=True)["categories"][1]


@pytest.mark.parametrize("kwargs", [
    {"draft_parent": True},
    {"draft": False, "selectable": True, "version": "a" * 16},
    {"draft": True, "selectable": True},
    {"draft": True, "version": "a" * 16},
])
def test_contradictory_category_contract_rejected(kwargs):
    with pytest.raises(CatalogUnavailable):
        _validate_tree(tree(**kwargs))


def test_non_boolean_draft_flag_is_rejected():
    with pytest.raises(ValidationError):
        tree(draft="true")
