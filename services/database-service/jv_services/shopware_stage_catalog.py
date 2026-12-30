"""Stage-only native UUID catalogue, with exact mappings from category level 3 onward."""
from dataclasses import dataclass

from .shopware_identity import _valid_id
from .shopware_stage_read import Resource, StageReadError, _exchange, _FIELDS, _project

DOMAINS = {
    "JV_DE": "https://jvmoebel.de",
    "JV_AT": "https://jvmoebel.at",
    "JV_CH": "https://jvmoebel.ch",
    "JV_CO_UK": "https://jvfurniture.co.uk",
}
PAGE_SIZE = 100
ATTRIBUTE_PAGE_SIZE = 500
DEFAULT_GROUPS = {"Farbe": "STRING", "Material": "STRING", "Breite": "FLOAT", "Höhe": "FLOAT", "Tiefe": "FLOAT"}


@dataclass(frozen=True)
class Binding:
    root: str
    language: str


def _eq(field, value):
    return {"type": "equals", "field": field, "value": value}


def _page(token, resource, filters, page=1, language=None, limit=PAGE_SIZE, cache=None):
    if type(page) is not int or not 1 <= page <= 200:
        raise StageReadError("catalog_page_invalid")
    def fetch():
        data = _exchange("POST", f"/api/search/{resource.value}", {
            "page": page, "limit": limit, "total-count-mode": 1,
            "filter": filters, "sort": [{"field": "id", "order": "ASC"}],
            "includes": {resource.value.replace("-", "_"): list(_FIELDS[resource])},
        }, token, language_id=language)
        raw, total = data.get("data"), data.get("total")
        if (not isinstance(raw, list) or type(total) is not int or total < 0
                or len(raw) != min(limit, max(0, total - (page - 1) * limit))):
            raise StageReadError("catalog_page_unverified")
        rows = [_project(resource, row) for row in raw]
        if len({row["id"] for row in rows}) != len(rows):
            raise StageReadError("catalog_duplicate_id")
        return rows, total
    return cache.read(["search", resource.value, filters, page, language, limit], fetch) if cache else fetch()


def _cache(reader):
    return getattr(reader, "catalog_cache", None)


def binding(reader, token, site):
    domain = DOMAINS.get(site)
    if not domain:
        raise StageReadError("shopware_site_invalid")
    rows, total = _page(token, Resource.SALES_CHANNEL_DOMAIN, [_eq("url", domain)], limit=2, cache=_cache(reader))
    if total != 1 or rows[0].get("url") != domain:
        raise StageReadError("shopware_domain_unverified")
    channel, language = rows[0].get("salesChannelId"), rows[0].get("languageId")
    if not _valid_id(channel) or not _valid_id(language):
        raise StageReadError("shopware_domain_unverified")
    row = reader._detail_with_bearer(token, Resource.SALES_CHANNEL, channel)
    root = row.get("navigationCategoryId")
    if row.get("active") is not True or not _valid_id(root):
        raise StageReadError("shopware_navigation_unverified")
    return Binding(root, language)


def _name(row):
    name = (row.get("translated") or {}).get("name") or row.get("name")
    return name if isinstance(name, str) and name.strip() else None


def category(reader, token, bound, category_id):
    row = reader._detail_with_bearer(token, Resource.CATEGORY, category_id, language_id=bound.language)
    level = row.get("level")
    if row.get("active") is not True or type(level) is not int or level < 1:
        raise StageReadError("shopware_category_unverified")
    path = row.get("path")
    parts = path.strip("|").split("|") if isinstance(path, str) and path else []
    if category_id != bound.root:
        if bound.root not in parts or len(parts) != level - 1 or not all(_valid_id(i) for i in parts):
            raise StageReadError("shopware_category_outside_navigation")
    return row, parts


def children(reader, token, bound, parent, page):
    parent = parent or bound.root
    parent_row, _ = category(reader, token, bound, parent)
    rows, total = _page(token, Resource.CATEGORY, [_eq("parentId", parent)],
                        page=page, language=bound.language, cache=_cache(reader))
    for row in rows:
        if (row.get("parentId") != parent or row.get("level") != parent_row["level"] + 1
                or type(row.get("active")) is not bool or type(row.get("childCount")) is not int
                or row["childCount"] < 0):
            raise StageReadError("shopware_category_child_unverified")
    return {"parent": parent, "items": [{**{k: row.get(k) for k in
             ("id", "level", "childCount", "type", "active")}, "name": _name(row)} for row in rows],
            "total": total, "page": page, "has_more": page * PAGE_SIZE < total}


def _mapping_rows(reader, token, bound, owner_id):
    filters = [_eq("categoryId", owner_id), _eq("active", True), _eq("enabled", True)]
    def read(page):
        return _page(token, Resource.CATEGORY_ATTRIBUTE, filters, page=page,
                     language=bound.language, limit=ATTRIBUTE_PAGE_SIZE, cache=_cache(reader))
    rows, total = read(1)
    if total > ATTRIBUTE_PAGE_SIZE * 20:
        raise StageReadError("shopware_attribute_catalog_too_large")
    for page in range(2, (total + ATTRIBUTE_PAGE_SIZE - 1) // ATTRIBUTE_PAGE_SIZE + 1):
        items, page_total = read(page)
        if page_total != total:
            raise StageReadError("shopware_attribute_catalog_changed")
        rows.extend(items)
    if len({row["id"] for row in rows}) != total:
        raise StageReadError("shopware_attribute_catalog_changed")
    for row in rows:
        if (row.get("categoryId") != owner_id or row.get("active") is not True
                or row.get("enabled") is not True or not isinstance(row.get("attributeName"), str)
                or not row["attributeName"].strip()):
            raise StageReadError("shopware_attribute_unverified")
    return sorted(rows, key=lambda row: (
        "VARIATION_THEME" not in str(row.get("featureRelevance") or "").split("|"),
        row["attributeName"].casefold(), row["id"],
    ))


def _default_attributes(reader, token):
    rows, total = _page(token, Resource.PROPERTY_GROUP,
                        [{"type": "equalsAny", "field": "name", "value": "|".join(DEFAULT_GROUPS)}],
                        limit=10, cache=_cache(reader))
    if total != len(DEFAULT_GROUPS) or {_name(row) for row in rows} != set(DEFAULT_GROUPS):
        raise StageReadError("shopware_default_groups_unverified")
    by_name = {_name(row): row for row in rows}
    return [{"id": by_name[name]["id"], "propertyGroupId": by_name[name]["id"],
             "attributeName": name, "attributeType": typ, "multiValue": False,
             "featureRelevance": None, "storage": "property", "source": "default"}
            for name, typ in DEFAULT_GROUPS.items()]


def _attribute_set(reader, token, bound, category_id):
    selected, path = category(reader, token, bound, category_id)
    if selected["level"] < 3:
        return None, [], "select_level_3"
    # The path lists absolute ancestors in order; check the selected category first.
    for level, owner_id in zip(range(selected["level"], 2, -1),
                               [category_id, *reversed(path[2:])], strict=True):
        owner = selected if owner_id == category_id else category(reader, token, bound, owner_id)[0]
        if owner["level"] != level:
            raise StageReadError("shopware_attribute_level_unverified")
        rows = _mapping_rows(reader, token, bound, owner_id)
        if rows:
            return owner, rows, None
    return None, _default_attributes(reader, token), "default_attributes"


def attributes(reader, token, bound, category_id, page):
    if type(page) is not int or not 1 <= page <= 200:
        raise StageReadError("catalog_page_invalid")
    owner, rows, reason = _attribute_set(reader, token, bound, category_id)
    total = len(rows)
    return {"category": category_id,
            "owner": {"id": owner["id"], "name": _name(owner), "level": owner["level"]} if owner else None,
            "items": rows[(page - 1) * PAGE_SIZE:page * PAGE_SIZE], "total": total,
            "page": page, "has_more": page * PAGE_SIZE < total, "reason": reason}


def options(reader, token, bound, category_id, attribute_id, page):
    _, attributes_for_category, _ = _attribute_set(reader, token, bound, category_id)
    attr = next((item for item in attributes_for_category if item["id"] == attribute_id), {})
    group = attr.get("propertyGroupId")
    if not _valid_id(group) or attr.get("attributeType") != "STRING":
        raise StageReadError("shopware_attribute_group_unverified")
    rows, total = _page(token, Resource.PROPERTY_OPTION, [_eq("groupId", group)],
                        page=page, language=bound.language, cache=_cache(reader))
    if any(row.get("groupId") != group or not isinstance(_name(row), str) for row in rows):
        raise StageReadError("shopware_property_option_unverified")
    return {"attribute": attribute_id, "items": [{**row, "name": _name(row)} for row in rows], "total": total,
            "page": page, "has_more": page * PAGE_SIZE < total}
