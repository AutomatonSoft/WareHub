"""Shared Stage metadata cache. Never store OAuth bearer tokens or errors."""
import hashlib
import json

from redis.exceptions import RedisError
from .shopware_stage_read import ShopwareStageReader, StageReadError


class CatalogCache:
    def __init__(self, redis, identity):
        self.redis = redis
        self.namespace = "warehub:shopware-stage:catalog:v2:" + hashlib.sha256(identity.encode()).hexdigest()

    def read(self, key, fetch):
        cache_key = self.namespace + ":" + hashlib.sha256(
            json.dumps(key, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        try:
            if (cached := self.redis.get(cache_key)) is not None:
                return json.loads(cached)
            # A second operator must reuse the first refresh, not fetch the same metadata again.
            with self.redis.lock(cache_key + ":lock", timeout=30, blocking_timeout=12):
                if (cached := self.redis.get(cache_key)) is not None:
                    return json.loads(cached)
                value = fetch()
                self.redis.setex(cache_key, 86400, json.dumps(value, ensure_ascii=False))
                return value
        except (RedisError, ValueError) as exc:
            raise StageReadError("shopware_catalog_cache_unavailable") from None


class CachedCatalogReader(ShopwareStageReader):
    def __init__(self, credentials, cache):
        super().__init__(credentials, enabled=True)
        self.catalog_cache = cache

    def _detail_with_bearer(self, bearer, resource, item_id, *, language_id=None):
        return self.catalog_cache.read(
            ["detail", resource.value, item_id, language_id],
            lambda: super(CachedCatalogReader, self)._detail_with_bearer(
                bearer, resource, item_id, language_id=language_id,
            ),
        )
