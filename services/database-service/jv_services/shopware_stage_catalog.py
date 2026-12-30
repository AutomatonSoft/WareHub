"""Stage-only native UUID catalogue, with the exact third-level attribute owner."""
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


@dataclass(frozen=True)
class Binding:
    root: str
    language: str


def _eq(field, value):
    return {"type": "equals", "field": field, "value": value}


def _page(token, resource, filters, page=1, language=None, limit=PAGE_SIZE):
    if type(page) is not int or not 1 <= page <= 200:
        raise StageReadError("catalog_page_invalid")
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


def binding(reader, token, site):
    domain = DOMAINS.get(site)
    if not domain:
        raise StageReadError("shopware_site_invalid")
    rows, total = _page(token, Resource.SALES_CHANNEL_DOMAIN, [_eq("url", domain)], limit=2)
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
                        page=page, language=bound.language)
    for row in rows:
        if (row.get("parentId") != parent or row.get("level") != parent_row["level"] + 1
                or type(row.get("active")) is not bool or type(row.get("childCount")) is not int
                or row["childCount"] < 0):
            raise StageReadError("shopware_category_child_unverified")
    return {"parent": parent, "items": [{**{k: row.get(k) for k in
             ("id", "level", "childCount", "type", "active")}, "name": _name(row)} for row in rows],
            "total": total, "page": page, "has_more": page * PAGE_SIZE < total}


def attribute_owner(reader, token, bound, category_id):
    row, path = category(reader, token, bound, category_id)
    if row["level"] < 3:
        return None
    if row["level"] == 3:
        return row
    owner_id = path[2]
    owner, _ = category(reader, token, bound, owner_id)
    if owner["level"] != 3:
        raise StageReadError("shopware_attribute_level_unverified")
    return owner


def attributes(reader, token, bound, category_id, page):
    owner = attribute_owner(reader, token, bound, category_id)
    if owner is None:
        return {"category": category_id, "owner": None, "items": [], "total": 0,
                "page": page, "has_more": False, "reason": "select_level_3"}
    rows, total = _page(token, Resource.CATEGORY_ATTRIBUTE,
                        [_eq("categoryId", owner["id"]), _eq("active", True), _eq("enabled", True)],
                        page=page, language=bound.language)
    for row in rows:
        if (row.get("categoryId") != owner["id"] or row.get("active") is not True
                or row.get("enabled") is not True or not isinstance(row.get("attributeName"), str)
                or not row["attributeName"].strip()):
            raise StageReadError("shopware_attribute_unverified")
    return {"category": category_id, "owner": {"id": owner["id"], "name": _name(owner), "level": 3},
            "items": rows, "total": total, "page": page, "has_more": page * PAGE_SIZE < total}


def options(reader, token, bound, category_id, attribute_id, page):
    owner = attribute_owner(reader, token, bound, category_id)
    if owner is None:
        raise StageReadError("shopware_attribute_level_required")
    attr = reader._detail_with_bearer(token, Resource.CATEGORY_ATTRIBUTE, attribute_id,
                                    language_id=bound.language)
    group = attr.get("propertyGroupId")
    if (attr.get("categoryId") != owner["id"] or attr.get("active") is not True
            or attr.get("enabled") is not True or not _valid_id(group)):
        raise StageReadError("shopware_attribute_group_unverified")
    rows, total = _page(token, Resource.PROPERTY_OPTION, [_eq("groupId", group)],
                        page=page, language=bound.language)
    if any(row.get("groupId") != group or not isinstance(_name(row), str) for row in rows):
        raise StageReadError("shopware_property_option_unverified")
    return {"attribute": attribute_id, "items": [{**row, "name": _name(row)} for row in rows], "total": total,
            "page": page, "has_more": page * PAGE_SIZE < total}
