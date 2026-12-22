"""Resolve explicitly configured SITE JV domain targets with read-only Stage evidence."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import re
from urllib.parse import urlsplit

from .shopware_identity import SiteTarget, _valid_id
from .shopware_stage_read import Resource, ShopwareStageReader, StageReadError


_SITE_KEY = re.compile(r"JV_[A-Z0-9_]{1,36}")
_HOST = re.compile(r"[a-z0-9.-]+")
_PATH = re.compile(r"(?:/[a-zA-Z0-9_-]+)*/?")
_MAX_SITES = 28
_MAX_DOMAIN_PAGES = 4
_INSTANCE = "shopware-stage-jv"


def _domain(value: object) -> tuple[str, str] | None:
    if not isinstance(value, str) or not value or value.strip() != value or not value.isascii():
        return None
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        if (
            parsed.scheme != "https" or host is None or not _HOST.fullmatch(host) or "." not in host
            or parsed.netloc != host or parsed.port is not None or parsed.query or parsed.fragment
            or any(char in value for char in ("?", "#", "\\", "\n", "\r", "\t"))
            or not _PATH.fullmatch(parsed.path)
        ):
            return None
    except ValueError:
        return None
    return host, parsed.path.rstrip("/") or "/"


@dataclass(frozen=True)
class DomainBinding:
    site_key: str
    url: str
    target: SiteTarget


@dataclass(frozen=True)
class VerifiedSiteTarget:
    binding: DomainBinding
    navigation_category_id: str
    locale_code: str
    currency_code: str


def bind_domains(
    configured: Mapping[str, str], records: Sequence[dict], *, complete: bool,
) -> tuple[DomainBinding, ...]:
    """Exact URL under an explicitly configured SITE JV key; no alias/seller inference."""
    if complete is not True:
        raise StageReadError("domain_inventory_incomplete")
    if not 0 < len(configured) <= _MAX_SITES:
        raise StageReadError("no_explicit_site_targets")
    indices = {}
    for key, value in configured.items():
        domain = _domain(value)
        if not isinstance(key, str) or not _SITE_KEY.fullmatch(key) or domain is None or domain in indices:
            raise StageReadError("unsafe_or_duplicate_stage_target")
        indices[domain] = key
    grouped = {domain: [] for domain in indices}
    for record in records:
        domain = _domain(record.get("url"))
        if domain in grouped:
            grouped[domain].append(record)
    bindings = []
    for domain, key in indices.items():
        matches = grouped[domain]
        if len(matches) != 1:
            raise StageReadError("exact_domain_missing_or_ambiguous")
        match = matches[0]
        try:
            target = SiteTarget(_INSTANCE, match.get("salesChannelId"), match.get("languageId"), match.get("currencyId"))
        except ValueError:
            raise StageReadError("stage_domain_binding_incomplete") from None
        bindings.append(DomainBinding(key, configured[key], target))
    return tuple(bindings)


def read_stage_site_targets(reader: ShopwareStageReader, configured: Mapping[str, str]) -> tuple[VerifiedSiteTarget, ...]:
    """One bounded Stage token, full domain pagination, exact deduplicated detail reads."""
    if not 0 < len(configured) <= _MAX_SITES:
        raise StageReadError("no_explicit_site_targets")
    domains = [_domain(value) for value in configured.values()]
    if (
        any(not isinstance(key, str) or not _SITE_KEY.fullmatch(key) for key in configured)
        or None in domains or len(domains) != len(set(domains))
    ):
        raise StageReadError("unsafe_or_duplicate_stage_target")
    bearer = reader._token()
    records = []
    total = None
    previous_id = ""
    for number in range(1, _MAX_DOMAIN_PAGES + 1):
        page = reader._search_with_bearer(bearer, Resource.SALES_CHANNEL_DOMAIN, page=number)
        if total is not None and total != page.total:
            raise StageReadError("domain_inventory_changed")
        total = page.total
        for row in page.records:
            if row["id"] <= previous_id:
                raise StageReadError("domain_inventory_changed")
            previous_id = row["id"]
            records.append(row)
        if len(records) >= total:
            break
    bindings = bind_domains(configured, records, complete=len(records) == total)

    details = {}

    def lookup(resource, identifier):
        key = (resource, identifier)
        if key not in details:
            details[key] = reader._detail_with_bearer(bearer, resource, identifier)
        return details[key]

    result = []
    for binding in bindings:
        target = binding.target
        channel = lookup(Resource.SALES_CHANNEL, target.sales_channel_id)
        language = lookup(Resource.LANGUAGE, target.language_id)
        currency = lookup(Resource.CURRENCY, target.currency_id)
        category = channel.get("navigationCategoryId")
        locale_id = language.get("localeId")
        if channel.get("active") is not True or not _valid_id(category) or not _valid_id(locale_id):
            raise StageReadError("channel_or_reference_not_ready")
        locale = lookup(Resource.LOCALE, locale_id).get("code")
        iso = currency.get("isoCode")
        if (
            not isinstance(locale, str) or not re.fullmatch(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8}){1,3}", locale)
            or not isinstance(iso, str) or not re.fullmatch(r"[A-Z]{3}", iso)
        ):
            raise StageReadError("locale_or_currency_unverified")
        result.append(VerifiedSiteTarget(binding, category, locale, iso))
    return tuple(result)


def read_configured_jv_stage_targets(
    reader: ShopwareStageReader, *, approved_domains: Mapping[str, str],
) -> tuple[VerifiedSiteTarget, ...]:
    """Use the same configured site catalog as JV discovery and batch selection."""
    from .source_config import jv_site_catalog

    configured_keys = [item["site_key"] for item in jv_site_catalog(lambda key: key)]
    if not configured_keys or len(configured_keys) != len(set(configured_keys)):
        raise StageReadError("invalid_legacy_site_catalog")
    if set(configured_keys) != set(approved_domains):
        # No DE fallback for MAIN; a separate French site needs explicit catalog onboarding.
        raise StageReadError("configured_site_mapping_incomplete_or_extra")
    return read_stage_site_targets(reader, {key: approved_domains[key] for key in configured_keys})


def configured_delivery_id(
    target: VerifiedSiteTarget, legacy_delivery_id: int, mapping: Mapping[tuple[str, str, int], str],
) -> str:
    """Resolve an explicit site/language/legacy ID to a Shopware delivery UUID."""
    if type(legacy_delivery_id) is not int or legacy_delivery_id < 0:
        raise StageReadError("invalid_legacy_delivery_identifier")
    exact = mapping.get((target.binding.site_key, target.binding.target.language_id, legacy_delivery_id))
    if not _valid_id(exact):
        raise StageReadError("delivery_binding_unapproved")
    return exact
