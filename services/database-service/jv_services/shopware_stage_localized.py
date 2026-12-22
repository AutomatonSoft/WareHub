"""Single approved, linked Stage product's localized text. No other writes."""
from dataclasses import dataclass
import http.client
import json
import re
import ssl
from urllib.parse import urlencode

from .shopware_identity import ProductIdentity, _valid_id
from .shopware_payload import LocalizedContent, ProductEvidence, ProductPacket, build_localized_patch
from .shopware_stage_read import (
    Resource, ShopwareStageReader, StageReadCredentials, StageReadError, _BEARER,
    _STAGE_HOST, _TIMEOUT_SECONDS, _exchange, _project, _search_request,
)
from .shopware_stage_targets import _domain, read_stage_site_targets


ARTICLE = re.compile(r"[A-Za-z0-9._-]{1,64}")
_SITES = ("JV_DE", "JV_AT", "JV_CH", "JV_CO_UK")


@dataclass(frozen=True)
class LocalizedPilot:
    site_key: str
    domain: str
    sales_channel_id: str
    language_id: str
    currency_id: str
    locale_code: str
    currency_code: str
    article: str
    ean: str
    product_id: str
    exclusive_language_ownership_approved: bool

    def __post_init__(self):
        if (
            self.site_key not in _SITES or _domain(self.domain) is None
            or not all(_valid_id(value) for value in (
                self.sales_channel_id, self.language_id, self.currency_id, self.product_id,
            ))
            or not isinstance(self.locale_code, str) or not re.fullmatch(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8}){1,3}", self.locale_code)
            or not isinstance(self.currency_code, str) or not re.fullmatch(r"[A-Z]{3}", self.currency_code)
            or not isinstance(self.article, str) or not ARTICLE.fullmatch(self.article)
            or not isinstance(self.ean, str) or not re.fullmatch(r"(?:[0-9]{8}|[0-9]{12,14})", self.ean)
            or self.exclusive_language_ownership_approved is not True
        ):
            raise ValueError("The exact localized pilot binding is not approved")


def parse_plain_content(value: object) -> LocalizedContent:
    required = {"name", "description"}
    seo = {"metaTitle": "meta_title", "metaDescription": "meta_description", "keywords": "keywords"}
    if not isinstance(value, dict) or not required <= set(value) <= required | set(seo):
        raise ValueError("Only title and description are allowed in this pilot")
    name, description = value["name"], value["description"]
    if (
        not isinstance(name, str) or not 0 < len(name) <= 255 or not name.strip()
        or not isinstance(description, str) or not 0 < len(description) <= 20000 or not description.strip()
        or any(character in name + description for character in "<>\x00")
    ):
        raise ValueError("Explicit plain-text title and description required")
    optional = {}
    for source, destination in seo.items():
        if source in value:
            raw = value[source]
            limit = 255 if source != "keywords" else 2000
            if not isinstance(raw, str) or len(raw) > limit or any(ch in raw for ch in "<>\x00"):
                raise ValueError("Exact plain-text SEO field required")
            optional[destination] = raw
    return LocalizedContent(name.strip(), description, **optional)


def _localized_packet(pilot: LocalizedPilot, target, product: dict, visibility: dict, content: LocalizedContent) -> ProductPacket:
    if (
        target.instance_key != "shopware-stage-jv" or target.sales_channel_id != pilot.sales_channel_id
        or target.language_id != pilot.language_id or target.currency_id != pilot.currency_id
        or product.get("id") != pilot.product_id or product.get("productNumber") != pilot.article
        or product.get("ean") != pilot.ean or "parentId" not in product or product["parentId"] is not None
        or type(product.get("childCount")) is not int or product["childCount"] != 0
        or visibility.get("salesChannelId") != pilot.sales_channel_id
        or visibility.get("productId") != pilot.product_id
        or type(visibility.get("visibility")) is not int or visibility["visibility"] not in (10, 20, 30)
    ):
        raise StageReadError("shopware_exact_pilot_identity_unverified")
    evidence = ProductEvidence(target, pilot.article, pilot.product_id, (ProductIdentity(pilot.product_id, pilot.article),))
    return build_localized_patch(
        family="JV", site_key=pilot.site_key, targets={pilot.site_key: target}, evidence=evidence,
        content=content, exclusive_language_evidence=pilot.exclusive_language_ownership_approved,
    )


def _localized_body(packet: ProductPacket, pilot: LocalizedPilot) -> bytes:
    if (
        packet.target.instance_key != "shopware-stage-jv" or packet.product_id != pilot.product_id
        or packet.target.sales_channel_id != pilot.sales_channel_id
        or packet.target.currency_id != pilot.currency_id or packet.language_id != pilot.language_id
        or packet.target.language_id != pilot.language_id
    ):
        raise StageReadError("shopware_localized_target_mismatch")
    content = parse_plain_content(packet.fields)
    return json.dumps(content.fields(), ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _write_access_token(credentials: StageReadCredentials) -> str:
    if any(not isinstance(value, str) or not value or value != value.strip() or len(value) > 512
           for value in (credentials.client_id, credentials.client_secret)):
        raise StageReadError("shopware_write_credentials_unconfigured")
    data = _exchange("POST", "/api/oauth/token", {
        "grant_type": "client_credentials", "client_id": credentials.client_id,
        "client_secret": credentials.client_secret, "scope": "write",
    }, None)
    token = data.get("access_token")
    if not isinstance(token, str) or not _BEARER.fullmatch(token) or str(data.get("token_type", "")).lower() != "bearer":
        raise StageReadError("shopware_write_auth_not_verified")
    return token


def _localized_request(*, method: str, pilot: LocalizedPilot, bearer: str, body: bytes | None) -> dict:
    if method not in ("GET", "PATCH") or (method == "PATCH") != (body is not None):
        raise StageReadError("shopware_localized_method_not_allowed")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    conn = http.client.HTTPSConnection(_STAGE_HOST, port=443, timeout=_TIMEOUT_SECONDS, context=context)
    try:
        headers = {"Authorization": "Bearer " + bearer, "Accept": "application/json",
                   "sw-language-id": pilot.language_id}
        if body is not None:
            headers.update({"Content-Type": "application/json", "sw-skip-trigger-flow": "1"})
        path = f"/api/product/{pilot.product_id}"
        if method == "GET":
            path += "?" + urlencode([("includes[product][]", field) for field in (
                "id", "productNumber", "ean", "parentId", "childCount", "name", "description",
            )])
        conn.request(method, path, body=body, headers=headers)
        with conn.getresponse() as response:
            if method == "PATCH" and response.status in (200, 204):
                return {}
            if (method != "GET" or response.status != 200
                    or response.getheader("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json"):
                raise StageReadError("shopware_localized_operation_unverified")
            raw = response.read(262145)
        if len(raw) > 262144:
            raise StageReadError("shopware_localized_readback_unverified")
        data = json.loads(raw)
        product = data.get("data") if isinstance(data, dict) else None
        if not isinstance(product, dict):
            raise StageReadError("shopware_localized_readback_unverified")
        return product
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        raise StageReadError("shopware_localized_operation_unverified") from None
    finally:
        conn.close()


class ShopwareStageLocalizedWriter:
    def __init__(self, pilot: LocalizedPilot, credentials: StageReadCredentials, *, enabled: bool = False):
        if enabled is not True:
            raise StageReadError("shopware_localized_pilot_disabled")
        self._pilot = pilot
        self._credentials = credentials

    def apply_once(self, *, reader: ShopwareStageReader, content: LocalizedContent, reserve_once) -> None:
        """Caller must supply a durable one-use reservation; return only on exact readback."""
        pilot = self._pilot
        chosen, = read_stage_site_targets(reader, {pilot.site_key: pilot.domain})
        if (chosen.locale_code, chosen.currency_code) != (pilot.locale_code, pilot.currency_code):
            raise StageReadError("shopware_localized_locale_currency_mismatch")
        token = _write_access_token(self._credentials)
        product = _localized_request(method="GET", pilot=pilot, bearer=token, body=None)
        path, body = _search_request(Resource.VISIBILITY, 1, None)
        body["filter"] = [{"type": "equals", "field": "productId", "value": pilot.product_id}]
        raw = _exchange("POST", path, body, token)
        rows = raw.get("data")
        if type(raw.get("total")) is not int or raw["total"] != 1 or not isinstance(rows, list) or len(rows) != 1:
            raise StageReadError("shopware_pilot_channel_exclusivity_unverified")
        visibility = _project(Resource.VISIBILITY, rows[0])
        packet = _localized_packet(pilot, chosen.binding.target, product, visibility, content)
        payload = _localized_body(packet, pilot)
        reserve_once(payload)
        _localized_request(method="PATCH", pilot=pilot, bearer=token, body=payload)
        after = _localized_request(method="GET", pilot=pilot, bearer=token, body=None)
        if (
            after.get("id") != pilot.product_id or after.get("productNumber") != pilot.article
            or after.get("ean") != pilot.ean or any(after.get(key) != value for key, value in packet.fields.items())
        ):
            raise StageReadError("shopware_localized_readback_unverified")
