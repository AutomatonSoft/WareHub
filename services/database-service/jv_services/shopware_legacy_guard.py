"""Default-off legacy JV write fence; read routes and other marketplaces are not selected."""
import os
import re


_SITE = re.compile(r"JV_[A-Z0-9_]{1,36}")


def legacy_jv_write_blocked(site: str, site_key: str | None) -> bool:
    if site != "JV" or os.getenv("APP_ENV") != "stage" or os.getenv("JV_SHOPWARE_STAGE_PROVIDER") not in (
        "shopware-pinned-create", "shopware-localized-pilot",
    ):
        return False
    raw = os.getenv("JV_SHOPWARE_STAGE_MIGRATED_SITE_KEYS", "")
    if not raw.strip():
        return False
    sites = [part.strip() for part in raw.split(",")]
    key = str(site_key or "").strip().upper()
    if not _SITE.fullmatch(key) or not all(_SITE.fullmatch(value) for value in sites):
        return True
    return key in sites
