"""Explicit SITE JV provider reads. Never invent legacy Cosmoshop product fields."""
import json
import os
import re

from rest_framework.response import Response

from .shopware_identity import _valid_id, read_channel_state
from .shopware_legacy_guard import legacy_jv_write_blocked
from .shopware_stage_completion_transport import read_links
from .shopware_stage_localized_view import _credentials, _unique_fields
from .shopware_stage_read import Resource, ShopwareStageReader, StageReadError
from .shopware_stage_targets import read_stage_site_targets


def _resolved(site_key):
    raw = os.getenv("JV_SHOPWARE_STAGE_READ_MAPPINGS", "")
    if not site_key or not raw or len(raw) > 65536:
        raise StageReadError("shopware_read_binding_required")
    try:
        config = json.loads(raw, object_pairs_hook=_unique_fields)
        mapping = config[site_key]
        if not isinstance(mapping, dict) or set(mapping) != {
            "domain", "channel_id", "language_id", "currency_id", "locale", "currency", "categories", "delivery",
        } or not all(_valid_id(mapping[name]) for name in ("channel_id", "language_id", "currency_id")):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise StageReadError("shopware_read_binding_required") from None
    reader = ShopwareStageReader(_credentials("JV_SHOPWARE_STAGE_READ"), enabled=True)
    exact, = read_stage_site_targets(reader, {site_key: mapping["domain"]})
    if (exact.binding.target.sales_channel_id, exact.binding.target.language_id, exact.binding.target.currency_id,
            exact.locale_code, exact.currency_code) != tuple(mapping[key] for key in (
        "channel_id", "language_id", "currency_id", "locale", "currency",
    )):
        raise StageReadError("shopware_read_binding_mismatch")
    return reader, exact, mapping


def _legacy_id_mapping(value, *, zero=False):
    if not isinstance(value, dict) or not 0 < len(value) <= 25:
        raise StageReadError("shopware_explicit_ui_mapping_required")
    result = {}
    for key, uuid in value.items():
        if not isinstance(key, str) or not re.fullmatch(r"0|[1-9][0-9]{0,9}", key) or not _valid_id(uuid):
            raise StageReadError("shopware_ui_mapping_invalid")
        if (key == "0" and not zero) or uuid in result.values() and not zero:
            raise StageReadError("shopware_ui_mapping_ambiguous")
        result[int(key)] = uuid
    return result


def lookup_native(site_key, article):
    reader, exact, _ = _resolved(site_key)
    bearer = reader._token()
    page = reader._search_with_bearer(bearer, Resource.PRODUCT, product_number=article)
    if page.total != 1 or len(page.records) != 1:
        raise StageReadError("shopware_product_missing_or_ambiguous")
    observed = page.records[0]
    product = reader._detail_with_bearer(
        bearer, Resource.PRODUCT, observed["id"], language_id=exact.binding.target.language_id,
    )
    if product.get("productNumber") != article or product.get("ean") != observed.get("ean"):
        raise StageReadError("shopware_product_binding_changed")
    # read_links only needs the exact remote product ID; never insert it into a legacy integer field.
    from types import SimpleNamespace
    links = read_links(Resource.VISIBILITY, pilot=SimpleNamespace(product_id=product["id"]), bearer=bearer)
    result = read_channel_state(target=exact.binding.target, active=product.get("active"),
                                visibilities=[(row.get("salesChannelId"), row.get("visibility")) for row in links])
    return {"provider": "shopware-stage", "site": "JV", "site_key": site_key,
            "shopware_product": product, "channel_state": result.value, "buyer_visibility": "not_proven",
            "legacy_snapshot_available": False}


def _requested_language(request, exact):
    value = request.query_params.get("language")
    if value and value.casefold() not in (exact.locale_code.casefold(), exact.locale_code.split("-")[0].casefold()):
        raise StageReadError("shopware_language_not_bound_to_site")


def read_shopware_lookup(request, site_key, article):
    # Older consumers cannot safely interpret entity UUIDs as local/Cosmoshop product IDs.
    if request.query_params.get("provider") != "shopware":
        return Response({"code": "shopware_native_product_contract_required", "provider": "shopware-stage"}, status=409)
    return _read_response(lambda: lookup_native(site_key, article))


def _read_response(action):
    try:
        return Response(action(), headers={"Cache-Control": "no-store"})
    except (StageReadError, TypeError, ValueError) as exc:
        return Response({"code": str(exc) if isinstance(exc, StageReadError) else "shopware_read_unverified",
                         "provider": "shopware-stage"}, status=409, headers={"Cache-Control": "no-store"})


def read_shopware_delivery(request, site_key):
    def load():
        reader, exact, config = _resolved(site_key)
        _requested_language(request, exact)
        selected = _legacy_id_mapping(config["delivery"], zero=True)
        token = reader._token()
        items = []
        for legacy_id, uuid in selected.items():
            row = reader._detail_with_bearer(token, Resource.DELIVERY_TIME, uuid, language_id=exact.binding.target.language_id)
            label, minimum, maximum, unit = (row.get(key) for key in ("name", "min", "max", "unit"))
            if (not isinstance(label, str) or not label.strip() or type(minimum) is not int
                    or type(maximum) is not int or not 0 <= minimum <= maximum
                    or unit not in ("hour", "day", "week", "month", "year")):
                raise StageReadError("shopware_delivery_metadata_unverified")
            items.append({"lieferzeitid": legacy_id, "id": legacy_id, "name": label,
                          "shopware_delivery_time_id": uuid, "min": minimum, "max": maximum, "unit": unit})
        return {"provider": "shopware-stage", "site": "JV", "site_key": site_key, "count": len(items),
                "items": items, "source": "explicit_shopware_mapping"}
    return _read_response(load)


def read_shopware_rubrics(request, site_key):
    def load():
        reader, exact, config = _resolved(site_key)
        _requested_language(request, exact)
        selected = _legacy_id_mapping(config["categories"])
        root = exact.navigation_category_id
        token = reader._token()
        by_uuid = {uuid: key for key, uuid in selected.items()}
        rows = {}
        for key, uuid in selected.items():
            row = reader._detail_with_bearer(token, Resource.CATEGORY, uuid, language_id=exact.binding.target.language_id)
            parent, name = row.get("parentId"), row.get("name")
            if row.get("active") is not True or not isinstance(name, str) or not name.strip() or uuid == root:
                raise StageReadError("shopware_category_unverified")
            if parent != root and parent not in by_uuid:
                raise StageReadError("shopware_category_parent_unmapped")
            rows[key] = {"id": key, "category_id": key, "parent_id": 0 if parent == root else by_uuid[parent],
                         "name": name, "shopware_category_id": uuid}
        children = {key: [] for key in [0, *rows]}
        for row in rows.values():
            children[row["parent_id"]].append(row)
        visited = set()

        def walk(key):
            tree = []
            for row in sorted(children[key], key=lambda item: item["id"]):
                category = row["id"]
                if category in visited:
                    raise StageReadError("shopware_category_tree_cycle")
                visited.add(category)
                tree.append({**row, "children": walk(category)})
            return tree

        tree = walk(0)
        if len(visited) != len(rows):
            raise StageReadError("shopware_category_tree_disconnected")
        return {"provider": "shopware-stage", "site": "JV", "site_key": site_key, "language": exact.locale_code,
                "count": len(rows), "items": list(rows.values()), "tree": tree}
    return _read_response(load)
