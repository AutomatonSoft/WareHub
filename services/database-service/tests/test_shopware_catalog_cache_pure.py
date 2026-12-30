import unittest
from contextlib import nullcontext
from jv_services.shopware_catalog_cache import CatalogCache
from jv_services.shopware_stage_read import StageReadError


class FakeRedis:
    def __init__(self):
        self.values = {}
        self.ttls = []
    def get(self, key):
        return self.values.get(key)
    def lock(self, key, **kwargs):
        return nullcontext()
    def setex(self, key, ttl, value):
        self.values[key] = value
        self.ttls.append(ttl)


class TestCache(unittest.TestCase):
    def test_daily_cache_shared_and_identity_scoped(self):
        cli = FakeRedis()
        a = CatalogCache(cli, "stage-client")
        b = CatalogCache(cli, "stage-client")
        calls = []
        def fetch():
            calls.append(1)
            return {"rows": ["test"]}
        self.assertEqual(a.read(["category", 1], fetch), b.read(["category", 1], fetch))
        self.assertEqual(len(calls), 1)
        self.assertEqual(cli.ttls, [86400])
        CatalogCache(cli, "other-client").read(["category", 1], fetch)
        self.assertEqual(len(calls), 2)

    def test_provider_error_not_cached(self):
        cli = FakeRedis()
        a = CatalogCache(cli, "stage-client")
        def failed():
            raise StageReadError("catalog_read_http_403")
        with self.assertRaisesRegex(StageReadError, "403"):
            a.read(["attribute"], failed)
        self.assertEqual(cli.values, {})
