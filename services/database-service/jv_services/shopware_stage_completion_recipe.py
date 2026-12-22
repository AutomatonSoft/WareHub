"""One base product and exact selected storefront/channel assignments; no locale copies."""
from dataclasses import dataclass
import re

from .shopware_identity import _valid_id
from .shopware_stage_targets import _domain


_SITE = re.compile(r"JV_[A-Z0-9_]{1,36}")


@dataclass(frozen=True)
class StorefrontBinding:
    key: str
    domain: str
    channel_id: str
    currency_id: str
    currency: str
    main_id: str
    main_category_id: str
    visibility_id: str
    visibility: int
    channel_domains: tuple[str, ...]

    def channel_terms(self):
        return (self.channel_id, self.currency_id, self.currency, self.main_id, self.main_category_id,
                self.visibility_id, self.visibility, self.channel_domains)


@dataclass(frozen=True)
class CompletionRecipe:
    categories: tuple[str, ...]
    ordered_media: tuple[tuple[str, str], ...]
    cover_id: str
    storefronts: tuple[StorefrontBinding, ...]
    selected_keys: tuple[str, ...] = ()

    @property
    def channels(self) -> tuple[StorefrontBinding, ...]:
        selected = set(self.selected_keys)
        anchored = {}
        for entry in self.storefronts:
            if entry.key in selected:
                anchored.setdefault(entry.channel_id, entry)
        return tuple(anchored[key] for key in sorted(anchored))

    @property
    def steps(self) -> tuple[str, ...]:
        return ("categories", *(f"main_category:{item.channel_id}" for item in self.channels),
                "ordered_media", "cover", *(f"visibility:{item.channel_id}" for item in self.channels))


def _ids(values, maximum=25):
    if not isinstance(values, list) or not 0 < len(values) <= maximum or not all(_valid_id(v) for v in values):
        raise ValueError("Exact bounded identifiers required")
    if len(values) != len(set(values)):
        raise ValueError("Duplicate association identifier")
    return tuple(values)


def parse_completion_recipe(config: dict, *, pilot, selected_keys=None) -> CompletionRecipe:
    if not isinstance(config, dict) or set(config) != {"categories", "media", "cover_id", "storefronts"}:
        raise ValueError("Explicit base product and storefront recipe required; translated copies are unsupported")
    categories = _ids(config["categories"])
    media = config["media"]
    if not isinstance(media, list) or not 0 < len(media) <= 25 or not all(
        isinstance(row, dict) and set(row) == {"id", "media_id"} for row in media
    ):
        raise ValueError("Exact ordered media UUIDs required")
    links = _ids([row["id"] for row in media])
    assets = _ids([row["media_id"] for row in media])
    if config["cover_id"] != links[0]:
        raise ValueError("Cover must be first ordered ProductMedia")
    bindings = config["storefronts"]
    if not isinstance(bindings, list) or not 0 < len(bindings) <= 25:
        raise ValueError("Explicit bounded storefront choices required")
    entries, keys, channels = [], set(), {}
    id_claims = {}
    for raw in bindings:
        fields = {"key", "domain", "channel_id", "currency_id", "currency", "main_id", "main_category_id",
                  "visibility_id", "visibility", "channel_domains"}
        if not isinstance(raw, dict) or set(raw) != fields:
            raise ValueError("Incomplete exact storefront binding")
        aliases = raw["channel_domains"]
        if (not isinstance(raw["key"], str) or not _SITE.fullmatch(raw["key"]) or raw["key"] in keys
                or _domain(raw["domain"]) is None
                or not all(_valid_id(raw[name]) for name in ("channel_id", "currency_id", "main_id", "visibility_id"))
                or not isinstance(raw["currency"], str) or not re.fullmatch(r"[A-Z]{3}", raw["currency"])
                or raw["main_category_id"] not in categories
                or type(raw["visibility"]) is not int or raw["visibility"] not in (10, 20, 30)
                or not isinstance(aliases, list) or not 0 < len(aliases) <= 20
                or not all(isinstance(url, str) and 0 < len(url) <= 255 for url in aliases)
                or len(aliases) != len(set(aliases)) or raw["domain"] not in aliases):
            raise ValueError("Unsafe storefront/channel mapping")
        entry = StorefrontBinding(**(raw | {"channel_domains": tuple(sorted(aliases))}))
        if entry.channel_id in channels and channels[entry.channel_id].channel_terms() != entry.channel_terms():
            raise ValueError("Aliases disagree on the same Shopware channel")
        for identifier in (entry.main_id, entry.visibility_id):
            if identifier in id_claims and id_claims[identifier] != entry.channel_id:
                raise ValueError("Association identifier reused across storefront channels")
            id_claims[identifier] = entry.channel_id
        channels[entry.channel_id] = entry
        keys.add(entry.key)
        entries.append(entry)
    if selected_keys is None:
        selected = ()
    elif (not isinstance(selected_keys, list) or not 0 < len(selected_keys) <= len(keys)
          or not all(isinstance(key, str) and key in keys for key in selected_keys)
          or len(selected_keys) != len(set(selected_keys))):
        raise ValueError("Select only exact owner-configured storefronts")
    else:
        selected = tuple(sorted(selected_keys))
    # Base language and price still come from the independent pilot identity.
    return CompletionRecipe(categories, tuple(zip(links, assets)), config["cover_id"], tuple(entries), selected)
