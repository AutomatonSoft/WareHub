"""Read only seller-scoped Temu taxonomy snapshots, never direct marketplace access."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from time import monotonic
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

_ORIGIN = "https://temuflow.automatonsoft.de/api/external/v1/catalog"
_CATEGORY = re.compile(r"[1-9][0-9]{0,18}")
_TOKEN = re.compile(r"[A-Za-z0-9._~+/-]{1,512}={0,2}")
_MAX_BODY = 2 * 1024 * 1024


class CatalogUnavailable(Exception):
    pass


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


# Observed draft-only evidence is distinct from the verified publication schema.
_OBSERVED_CATEGORY = "12145"
_OBSERVED_REQUIRED = {"1764971", "1764976", "1764972"}
_OBSERVED_VERSION = "92ed1d21b5e937870a521e1813f89bdd90d34b46f82f31c8a3b62dc6c67fb4b7"
# Hash the COMPLETE reviewed canonical JSON projection, including original observation time.
_OBSERVED_PROJECTION_SHA256 = "904df09de9f7bc135acdd25470c7f38bb137a6af58d9ff4a23bdd7bf8a47aea0"


class ObservedOption(_Model):
    vid: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    label: str = Field(min_length=1, max_length=180)
    parent_vids: list[str] | None = Field(max_length=100)


class ObservedParentCondition(_Model):
    parent_vids: list[str] = Field(min_length=1, max_length=100)
    vids: list[str] = Field(min_length=1, max_length=1000)


class ObservedShowCondition(_Model):
    parent_ref_pid: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    parent_vids: list[str] = Field(min_length=1, max_length=100)


class ObservedAttribute(_Model):
    template_pid: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    property_pid: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    ref_pid: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    name: str = Field(min_length=1, max_length=180)
    required: bool
    property_value_type: int
    control_type: int
    show_type: int
    input_kind: Literal["single_select", "unsupported"]
    parent_template_pid: str | None = Field(pattern=r"^[1-9][0-9]{0,18}$")
    options: list[ObservedOption] | None = Field(max_length=1000)
    parent_conditions: list[ObservedParentCondition] | None = Field(max_length=100)
    show_condition: list[ObservedShowCondition] | None = Field(max_length=100)
    units: None
    min_value: str = Field(max_length=100)
    max_value: str = Field(max_length=100)
    value_precision: int
    value_rule: int
    choose_max_num: int


class ObservedSchema(_Model):
    status: Literal["OBSERVED_CONTRACT_UNVERIFIED"]
    observed_version: Literal[_OBSERVED_VERSION]
    observed_at: str = Field(min_length=20, max_length=40)
    category_echo: bool
    attributes: list[ObservedAttribute] = Field(min_length=1, max_length=200)
    goods_spec_properties: None


class Category(_Model):
    category_id: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    name: str = Field(min_length=1, max_length=180)
    parent_id: str | None = Field(pattern=r"^[1-9][0-9]{0,18}$")
    selectable: bool
    draft_selectable: bool = False
    schema_version: str | None = Field(pattern=r"^[a-f0-9]{16}$")
    observed_schema: ObservedSchema | None = None


class Tree(_Model):
    seller_id: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    tree: Literal["AVAILABLE", "UNAVAILABLE"]
    tree_reason: Literal["TAXONOMY_NOT_SYNCED", "TAXONOMY_STALE", "CATALOG_UNAVAILABLE"] | None
    observed_at: str | None = Field(min_length=20, max_length=40)
    categories: list[Category] = Field(max_length=10000)


class AttributeChoice(_Model):
    id: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    value: str = Field(min_length=1, max_length=180)


class Dependency(_Model):
    parent_key: str | None
    parent_values: list[Literal["REVIEW_REQUIRED"]] = Field(max_length=100)
    show_condition: int | str | bool | None


class Attribute(_Model):
    key: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    name: str = Field(min_length=1, max_length=180)
    required: bool
    control_type: int | None
    input_kind: Literal["unsupported", "single_select"]
    allowed_values: list[AttributeChoice] = Field(max_length=1000)
    units: list[str] = Field(max_length=40)
    depends_on: Dependency


class Constraints(_Model):
    country_of_origin_required: Literal[True]
    variations_required: Literal[True]
    packages: Literal["exactly one"]


class Schema(_Model):
    seller_id: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    category_id: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    schema_version: str = Field(pattern=r"^[a-f0-9]{16}$")
    observed_at: str = Field(min_length=20, max_length=40)
    constraints: Constraints
    attributes: list[Attribute] = Field(max_length=200)


def _fresh(value: str) -> bool:
    at = datetime.fromisoformat(value)
    return at.utcoffset() is not None and timedelta(0) <= datetime.now(timezone.utc) - at <= timedelta(days=7)


class CategoryDraftInvalid(ValueError):
    pass


def assert_current_category_draft(schema: dict, draft, version: str) -> None:
    if schema["category_id"] != draft.category_id or schema["schema_version"] != version:
        raise CategoryDraftInvalid("TEMUFLOW_CATEGORY_SCHEMA_CHANGED")
    if (not _fresh(schema["observed_at"]) or len(draft.packages or []) != 1
            or not draft.country_of_origin or not draft.variations):
        raise CategoryDraftInvalid("TEMUFLOW_CATEGORY_CONSTRAINT_UNVERIFIED")
    rows = {row["key"]: row for row in schema["attributes"]}
    given = {row.key: row.values for row in draft.attributes or []}
    if len(given) != len(draft.attributes or []) or not set(given) <= rows.keys():
        raise CategoryDraftInvalid("TEMUFLOW_CATEGORY_ATTRIBUTES_INVALID")
    for key, current in rows.items():
        if not current["required"] and key not in given:
            continue
        if current["input_kind"] != "single_select":
            raise CategoryDraftInvalid("TEMUFLOW_CATEGORY_ATTRIBUTES_UNSUPPORTED")
        if key not in given or len(given[key]) != 1 or given[key][0] not in {
            option["value"] for option in current["allowed_values"]
        }:
            raise CategoryDraftInvalid("TEMUFLOW_CATEGORY_ATTRIBUTES_INVALID")


def _observed_label(value: str) -> bool:
    # Keep actual meaningful NBSPs, but reject control or formatting characters.
    return bool(value.strip()) and value.replace("\u00a0", " ").isprintable()


def _observed_ids(values: list[str], *, unique: bool = True) -> bool:
    return (all(_CATEGORY.fullmatch(value) for value in values)
            and (not unique or len(set(values)) == len(values)))


def _validate_observed_schema(row: Category) -> None:
    if "observed_schema" not in row.model_fields_set:
        return
    data = row.observed_schema
    if (data is None or row.category_id != _OBSERVED_CATEGORY or row.selectable
            or not row.draft_selectable or row.schema_version is not None
            or not _fresh(data.observed_at)):
        raise CatalogUnavailable
    canonical = json.dumps(data.model_dump(mode="json"), ensure_ascii=True, separators=(",", ":"),
                           sort_keys=True, allow_nan=False).encode("ascii")
    if hashlib.sha256(canonical).hexdigest() != _OBSERVED_PROJECTION_SHA256:
        raise CatalogUnavailable
    props = {item.template_pid: item for item in data.attributes}
    if (len(props) != len(data.attributes)
            or len({item.property_pid for item in data.attributes}) != len(props)
            or len({item.ref_pid for item in data.attributes}) != len(props)
            or {key for key, item in props.items() if item.required} != _OBSERVED_REQUIRED):
        raise CatalogUnavailable
    for item in data.attributes:
        options = item.options or []
        if (not _observed_label(item.name) or any(not _observed_label(o.label) for o in options)
                or len({o.vid for o in options}) != len(options)
                or item.required and (item.input_kind != "single_select"
                    or len({o.label for o in options}) != len(options))
                or item.input_kind == "single_select" and (
                    item.property_value_type != 0 or item.control_type != 1
                    or item.choose_max_num != 1 or not options or item.show_condition is not None)
                or any(not _observed_ids(o.parent_vids or []) for o in options)):
            raise CatalogUnavailable
        parent = props.get(item.parent_template_pid or "")
        if item.parent_template_pid is None:
            if item.parent_conditions is not None or item.show_condition is not None or any(o.parent_vids is not None for o in options):
                raise CatalogUnavailable
        else:
            if parent is None or parent is item:
                raise CatalogUnavailable
            parent_ids = {o.vid for o in parent.options or []}
            conditions = item.parent_conditions or []
            if any(not _observed_ids(c.parent_vids) or not _observed_ids(c.vids)
                   or not set(c.parent_vids) <= parent_ids for c in conditions):
                raise CatalogUnavailable
            for option in options:
                covered = {vid for condition in conditions if option.vid in condition.vids
                           for vid in condition.parent_vids}
                if not covered or covered != set(option.parent_vids or []) or not covered <= parent_ids:
                    raise CatalogUnavailable
            for condition in item.show_condition or []:
                if (condition.parent_ref_pid != parent.ref_pid or not _observed_ids(condition.parent_vids)
                        or not set(condition.parent_vids) <= parent_ids):
                    raise CatalogUnavailable
        seen = {item.template_pid}
        while parent is not None:
            if parent.template_pid in seen:
                raise CatalogUnavailable
            seen.add(parent.template_pid)
            parent = props.get(parent.parent_template_pid or "")
    # Only this reviewed required graph can render conditional draft controls.
    if (props["1764971"].parent_template_pid is not None
            or any(props[key].parent_template_pid != "1764971"
                   for key in ("1764976", "1764972"))):
        raise CatalogUnavailable


def _validate_tree(tree: Tree) -> None:
    if tree.tree == "UNAVAILABLE":
        if tree.categories or tree.observed_at is not None or tree.tree_reason is None:
            raise CatalogUnavailable
        return
    rows = {row.category_id: row for row in tree.categories}
    if (not rows or len(rows) != len(tree.categories) or tree.tree_reason is not None
            or tree.observed_at is None or not _fresh(tree.observed_at)):
        raise CatalogUnavailable
    ancestors = {row.parent_id for row in rows.values() if row.parent_id is not None}
    for row in rows.values():
        _validate_observed_schema(row)
        if (not row.name.isprintable() or row.selectable != (row.schema_version is not None)
                or (row.selectable or row.draft_selectable) and row.category_id in ancestors
                or row.selectable and "draft_selectable" in row.model_fields_set and not row.draft_selectable):
            raise CatalogUnavailable
        seen = {row.category_id}
        parent = row.parent_id
        while parent is not None:
            if parent in seen or parent not in rows or len(seen) >= 16:
                raise CatalogUnavailable
            seen.add(parent)
            parent = rows[parent].parent_id


def _validate_schema_fields(data: Schema) -> None:
    if len(data.attributes) > 200 or len({item.key for item in data.attributes}) != len(data.attributes):
        raise CatalogUnavailable
    for item in data.attributes:
        dep = item.depends_on
        choices = item.allowed_values
        if (not item.name.isprintable() or any(not option.value.isprintable() for option in choices)
                or len({option.id for option in choices}) != len(choices)
                or len({option.value for option in choices}) != len(choices)):
            raise CatalogUnavailable
        if item.input_kind == "single_select" and (
            not choices or item.control_type is None or item.units
            or dep.parent_key is not None or dep.parent_values or dep.show_condition is not None
        ):
            raise CatalogUnavailable


def read_catalog(*, key: str, seller_id: str, category_id: str | None = None) -> dict:
    if not _TOKEN.fullmatch(key) or not _CATEGORY.fullmatch(seller_id):
        raise CatalogUnavailable
    if category_id is not None and not _CATEGORY.fullmatch(category_id):
        raise CatalogUnavailable
    suffix = f"/categories/{category_id}/schema/" if category_id else "/categories/"
    try:
        deadline = monotonic() + 6
        with httpx.Client(trust_env=False, follow_redirects=False, verify=True, timeout=httpx.Timeout(4, connect=2)) as client:
            with client.stream("GET", _ORIGIN + suffix,
                               headers={"Authorization": f"Bearer {key}", "Accept": "application/json",
                                        "Accept-Encoding": "identity"}) as reply:
                if (reply.status_code != 200 or reply.headers.get("content-type", "").partition(";")[0] != "application/json"
                        or reply.headers.get("content-encoding", "identity").lower() != "identity"):
                    raise CatalogUnavailable
                raw = bytearray()
                for part in reply.iter_raw(chunk_size=8192):
                    raw.extend(part)
                    if len(raw) > _MAX_BODY or monotonic() >= deadline:
                        raise CatalogUnavailable
        data = (Schema if category_id else Tree).model_validate_json(bytes(raw))
        if data.seller_id != seller_id:
            raise CatalogUnavailable
        if isinstance(data, Tree):
            _validate_tree(data)
        else:
            if data.category_id != category_id or not _fresh(data.observed_at):
                raise CatalogUnavailable
            _validate_schema_fields(data)
        # Preserve omission for legacy confirmed rows; explicit false means draft-ineligible.
        return data.model_dump(exclude={"seller_id"}, exclude_unset=isinstance(data, Tree))
    except (httpx.HTTPError, ValidationError, ValueError):
        raise CatalogUnavailable from None
