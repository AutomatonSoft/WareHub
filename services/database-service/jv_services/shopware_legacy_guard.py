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


def legacy_jv_toggle_blocked(site_key: str | None) -> bool:
    if legacy_jv_write_blocked("JV", site_key):
        return True
    if os.getenv("APP_ENV") != "stage" or os.getenv("JV_SHOPWARE_STAGE_TOGGLE_ENABLED") != "1":
        return False
    import json
    try:
        selected = json.loads(os.getenv("JV_SHOPWARE_STAGE_PINNED_TOGGLE", ""))["pilot"]["site_key"]
        if not isinstance(selected, str) or not _SITE.fullmatch(selected):
            return True
    except (TypeError, ValueError, KeyError):
        return True
    return not site_key or str(site_key).strip().upper() == selected


def use_shopware_read(site, site_key):
    if site != "JV" or os.getenv("APP_ENV") != "stage":
        return False
    keys = {item.strip() for item in os.getenv("JV_SHOPWARE_STAGE_READ_SITE_KEYS", "").split(",") if item.strip()}
    if keys and not all(re.fullmatch(r"JV_[A-Z0-9_]{1,36}", key) for key in keys):
        return True
    return legacy_jv_write_blocked(site, site_key) or bool(keys and (not site_key or site_key in keys))
