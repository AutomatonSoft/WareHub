"""Validated server-owned Shopware association recipe (no I/O)."""
from dataclasses import dataclass

from .shopware_identity import _valid_id
from .shopware_stage_localized import parse_plain_content
from .shopware_stage_targets import _domain


@dataclass(frozen=True)
class CompletionRecipe:
    categories: tuple[str, ...]
    main_id: str
    main_category_id: str
    ordered_media: tuple[tuple[str, str], ...]
    cover_id: str
    locales: tuple[tuple[str, str, str, dict], ...]
    visibility_id: str
    visibility: int
    channel_domains: tuple[str, ...]

    @property
    def steps(self) -> tuple[str, ...]:
        return ("categories", "main_category", "ordered_media", "cover",
                *(f"language:{item[0]}" for item in self.locales), "channel_visibility")


def _ids(values, maximum=25):
    if not isinstance(values, list) or not 0 < len(values) <= maximum or not all(_valid_id(v) for v in values):
        raise ValueError("Exact bounded identifiers required")
    if len(values) != len(set(values)):
        raise ValueError("Duplicate association identifier")
    return tuple(values)


def parse_completion_recipe(config: dict, *, pilot) -> CompletionRecipe:
    fields = {"categories", "main_id", "main_category_id", "media", "cover_id", "locales",
              "visibility_id", "visibility", "channel_domains"}
    if not isinstance(config, dict) or set(config) != fields:
        raise ValueError("All association decisions must be explicit")
    categories = _ids(config["categories"])
    if (not _valid_id(config["main_id"]) or config["main_category_id"] not in categories
            or not _valid_id(config["visibility_id"]) or type(config["visibility"]) is not int
            or config["visibility"] not in (10, 20, 30)):
        raise ValueError("Invalid main category or visibility binding")
    raw_media = config["media"]
    if not isinstance(raw_media, list) or not 0 < len(raw_media) <= 25 or not all(
        isinstance(row, dict) and set(row) == {"id", "media_id"} for row in raw_media
    ):
        raise ValueError("Exact ordered media UUIDs required")
    links = _ids([row["id"] for row in raw_media])
    assets = _ids([row["media_id"] for row in raw_media])
    if config["cover_id"] != links[0]:
        raise ValueError("Cover must be first ordered ProductMedia")
    aliases = config["channel_domains"]
    if (not isinstance(aliases, list) or not 0 < len(aliases) <= 20
            or not all(isinstance(url, str) and 0 < len(url) <= 255 for url in aliases)
            or len(aliases) != len(set(aliases)) or pilot.domain not in aliases):
        raise ValueError("Exact approved channel alias set required")
    raw_locales = config["locales"]
    if not isinstance(raw_locales, list) or len(raw_locales) > 4:
        raise ValueError("An explicit additional locale plan is required")
    locales = []
    for row in raw_locales:
        if not isinstance(row, dict) or set(row) != {"language_id", "locale", "domain", "name", "description"}:
            raise ValueError("Missing translated language binding")
        language, locale, domain = row["language_id"], row["locale"], row["domain"]
        if (not _valid_id(language) or language == pilot.language_id or not isinstance(locale, str)
                or _domain(domain) is None or domain not in aliases
                or any(language == prior[0] or domain == prior[2] for prior in locales)):
            raise ValueError("Invalid translated language target")
        locales.append((language, locale, domain, parse_plain_content({
            "name": row["name"], "description": row["description"],
        }).fields()))
    return CompletionRecipe(categories, config["main_id"], config["main_category_id"], tuple(zip(links, assets)),
                            config["cover_id"], tuple(locales), config["visibility_id"],
                            config["visibility"], tuple(aliases))
