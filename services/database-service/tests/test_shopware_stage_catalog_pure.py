import unittest
from unittest.mock import patch

from jv_services.shopware_stage_catalog import (
    Binding, attributes, children, options,
)
from jv_services.shopware_stage_read import Resource, StageReadError, _allowed_request


ROOT = "1" * 32
L2 = "2" * 32
L3 = "3" * 32
L4 = "4" * 32
OTHER = "5" * 32
ATTRIBUTE = "6" * 32
GROUP = "7" * 32
LANGUAGE = "8" * 32
OPTION = "9" * 32
BOUND = Binding(ROOT, LANGUAGE)


def row(id, level, parents, name, **extra):
    return {"id": id, "level": level, "path": "|" + "|".join(parents) + "|" if parents else None,
            "parentId": parents[-1] if parents else None, "active": True,
            "name": None, "translated": {"name": name}, "childCount": 2, "type": "page", **extra}


class Reader:
    def __init__(self):
        self.rows = {
            ROOT: row(ROOT, 1, [], "root"),
            L2: row(L2, 2, [ROOT], "Möbel & Wohnen"),
            L3: row(L3, 3, [ROOT, L2], "Sofas"),
            L4: row(L4, 4, [ROOT, L2, L3], "Ecksofas"),
            OTHER: row(OTHER, 3, ["a"*32, "b"*32], "Other channel"),
        }
        self.attr = {"id": ATTRIBUTE, "categoryId": L3, "active": True, "enabled": True,
                     "attributeName": "Material", "attributeType": "STRING", "propertyGroupId": GROUP}
    def _detail_with_bearer(self, token, resource, item_id, **kwargs):
        if resource == Resource.CATEGORY_ATTRIBUTE and item_id == ATTRIBUTE:
            return self.attr
        return self.rows[item_id]


class TestCatalog(unittest.TestCase):
    def setUp(self):
        self.reader = Reader()

    @patch("jv_services.shopware_stage_catalog._exchange")
    def test_children_use_exact_parent_and_translation(self, exchange):
        active = self.reader.rows[L3]
        inactive = {**row(OTHER, 3, [ROOT, L2], "inactive"), "active": False}
        exchange.return_value = {"total": 2, "data": [active, inactive]}
        result = children(self.reader, "test", BOUND, L2, 1)
        self.assertEqual([x["name"] for x in result["items"]], ["Sofas", "inactive"])
        self.assertFalse(result["items"][1]["active"])
        self.assertEqual(exchange.call_args.args[2]["filter"], [{"type":"equals","field":"parentId","value":L2}])

    @patch("jv_services.shopware_stage_catalog._exchange")
    def test_level_four_uses_level_three_attributes(self, exchange):
        exchange.side_effect = [{"total": 0, "data": []}, {"total": 1, "data": [self.reader.attr]}]
        result = attributes(self.reader, "test", BOUND, L4, 1)
        self.assertEqual(result["owner"]["id"], L3)
        self.assertEqual(result["items"][0]["attributeName"], "Material")
        self.assertEqual([c.args[2]["filter"][0]["value"] for c in exchange.call_args_list], [L4, L3])

    @patch("jv_services.shopware_stage_catalog._exchange")
    def test_level_four_uses_its_own_mappings_first(self, exchange):
        own = {**self.reader.attr, "categoryId": L4}
        exchange.return_value = {"total": 1, "data": [own]}
        result = attributes(self.reader, "test", BOUND, L4, 1)
        self.assertEqual(result["owner"]["level"], 4)
        self.assertEqual(result["owner"]["id"], L4)
        self.assertEqual(exchange.call_count, 1)

    @patch("jv_services.shopware_stage_catalog._exchange")
    def test_no_fallback_above_three(self, exchange):
        common = [{"id": str(i+1) * 32, "name": name} for i, name in enumerate(
            ["Farbe", "Material", "Breite", "Höhe", "Tiefe"])]
        exchange.side_effect = [{"total": 0, "data": []}, {"total": 0, "data": []}, {"total": 5, "data": common}]
        result = attributes(self.reader, "test", BOUND, L4, 1)
        self.assertIsNone(result["owner"])
        self.assertEqual(result["reason"], "default_attributes")
        self.assertEqual(result["total"], 5)
        self.assertEqual([c.args[2]["filter"][0]["value"] for c in exchange.call_args_list[:2]], [L4, L3])
        self.assertEqual([x["attributeType"] for x in result["items"]], ["STRING","STRING","FLOAT","FLOAT","FLOAT"])

    @patch("jv_services.shopware_stage_catalog._exchange")
    def test_level_five_uses_nearest_mapped_parent_four(self, exchange):
        l5 = "a" * 32
        self.reader.rows[l5] = row(l5, 5, [ROOT, L2, L3, L4], "Deep category")
        attr4 = {**self.reader.attr, "categoryId": L4}
        exchange.side_effect = [{"total": 0, "data": []}, {"total": 1, "data": [attr4]}]
        result = attributes(self.reader, "test", BOUND, l5, 1)
        self.assertEqual(result["owner"]["id"], L4)
        self.assertEqual(exchange.call_count, 2)

    @patch("jv_services.shopware_stage_catalog._exchange")
    def test_level_two_no_attribute_query(self, exchange):
        result = attributes(self.reader, "test", BOUND, L2, 1)
        self.assertEqual(result["reason"], "select_level_3")
        exchange.assert_not_called()

    @patch("jv_services.shopware_stage_catalog._exchange")
    def test_other_store_and_inactive_not_selectable(self, exchange):
        with self.assertRaisesRegex(StageReadError, "outside_navigation"):
            attributes(self.reader, "test", BOUND, OTHER, 1)
        self.reader.rows[L4]["active"] = False
        with self.assertRaisesRegex(StageReadError, "category_unverified"):
            attributes(self.reader, "test", BOUND, L4, 1)
        exchange.assert_not_called()

    @patch("jv_services.shopware_stage_catalog._exchange")
    def test_denied_read_remains_error_not_empty(self, exchange):
        exchange.side_effect = StageReadError("catalog_read_http_403")
        with self.assertRaisesRegex(StageReadError, "403"):
            attributes(self.reader, "test", BOUND, L4, 1)

    @patch("jv_services.shopware_stage_catalog._exchange")
    def test_options_only_for_exact_attribute_group(self, exchange):
        mapping = {"total": 1, "data": [self.reader.attr.copy()]}
        exchange.side_effect = [{"total": 0, "data": []}, mapping, {"total": 1, "data": [
            {"id": OPTION, "groupId": GROUP, "name": None, "translated": {"name": "synthetic option"}}]}]
        result = options(self.reader, "test", BOUND, L4, ATTRIBUTE, 1)
        self.assertEqual(result["items"][0]["name"], "synthetic option")
        self.assertEqual(exchange.call_args.args[2]["filter"][0]["value"], GROUP)
        exchange.side_effect = [{"total": 0, "data": []}, mapping]
        with self.assertRaisesRegex(StageReadError, "group_unverified"):
            options(self.reader, "test", BOUND, L4, OTHER, 1)

    @patch("jv_services.shopware_stage_catalog._exchange")
    def test_variation_theme_prioritized_across_all_pages(self, exchange):
        mappings = [{**self.reader.attr, "id": f"{i+100:032x}", "categoryId": L4,
                     "attributeName": f"Attr {i:03d}", "featureRelevance": None} for i in range(501)]
        mappings[-1]["featureRelevance"] = "PRODUCT_DETAILS|VARIATION_THEME"
        exchange.side_effect = [{"total": 501, "data": mappings[:500]},
                                {"total": 501, "data": mappings[500:]}]
        result = attributes(self.reader, "test", BOUND, L4, 1)
        self.assertEqual(result["items"][0]["id"], mappings[-1]["id"])
        self.assertEqual(result["total"], 501)
        self.assertTrue(result["has_more"])

    def test_transport_never_allows_write(self):
        for route in ("/api/category", "/api/jv-catalog-category-attribute", "/api/property-group-option"):
            self.assertFalse(_allowed_request("POST", route, has_body=True, authenticated=True))
            self.assertFalse(_allowed_request("PATCH", route + "/" + ATTRIBUTE, has_body=True, authenticated=True))
        self.assertTrue(_allowed_request("POST", "/api/search/jv-catalog-category-attribute", has_body=True, authenticated=True))


if __name__ == "__main__":
    unittest.main()
