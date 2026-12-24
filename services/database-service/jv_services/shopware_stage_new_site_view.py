"""Default-off, owner-pinned NEW_SITE route; one inactive Shopware POST."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import hmac
import json
import os

from rest_framework.response import Response

from .shopware_legacy_guard import legacy_jv_write_blocked
from .shopware_stage_completion_recipe import parse_completion_recipe
from .shopware_stage_create_view import _DIGEST, _decimal, approved_payload_hash
from .shopware_stage_inactive_create import (
    ScalarCreateMappings, _equivalent_eans, _exact_json, _exact_product_http, _reserve,
    _search_total, _terminal,
)
from .shopware_stage_localized import LocalizedPilot, _write_access_token
from .shopware_stage_localized_view import _credentials, _unique_fields
from .shopware_stage_new_site import matching_new_site_readback, new_site_body
from .shopware_stage_pilot_auth import stage_admin_with_csrf
from .shopware_stage_read import Resource, ShopwareStageReader, StageReadError
from .shopware_stage_targets import read_stage_site_targets
from .source_config import jv_site_catalog


def _current_local_ownership(source, pilot, owner):
    """Called in the same durable transaction as the one-shot reservation."""
    from django.apps import apps
    from django.db import connection
    from django.db.models import Q
    from django.db.models.functions import Trim
    from catalog_core.models import ImportedProduct
    from database.ean_ownership import ean_fields, serialize_ean_ownership
    from database.models import EANPool, EANUsage, Ean, EbayListing, IdempotencyRecord, Kid, ProductAttributes
    from hood_service.models import HoodApiResponseJV, HoodApiResponseXL, HoodProductSnapshot
    from kaufland.models import KauflandPublication, Product as KauflandCatalogProduct
    from otto_service.models import OttoProductJV, OttoProductXL, OttoPublication

    if connection.vendor != "postgresql":
        raise StageReadError("shopware_new_site_ownership_lock_unavailable")
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL lock_timeout = '750ms'")
    aliases = _equivalent_eans(pilot.ean)
    # Match TEMU: Kid, Ean, inventory and exact pool row before the GTIN slot.
    kid = Kid.objects.select_for_update().filter(pk=source["kid_id"], account="JV", archived=False).first()
    eans = Ean.objects.select_for_update().filter(kid=kid).first() if kid else None
    if kid is None or eans is None or eans.main_ean_jv != pilot.ean:
        raise StageReadError("shopware_new_site_jv_ean_ownership_unverified")
    attrs = ProductAttributes.objects.select_for_update().filter(kid=kid).first()
    pool = EANPool.objects.select_for_update().filter(pk=owner["pool_id"], ean=pilot.ean).first()
    if (pool is None or pool.status != "reserved" or pool.reserved_by != owner["reserved_by"]
            or pool.reserved_at is None or attrs is None or type(attrs.quantity) is not int
            or attrs.quantity != source["stock"]):
        raise StageReadError("shopware_new_site_exact_pool_or_stock_unverified")
    # All supported alias spellings for base stage; the paired TEMU branch
    # normalizes these into the same single lock when both changes merge.
    with serialize_ean_ownership(aliases):
        fields = ean_fields(Ean)
        owners = Ean.objects.exclude(kid=kid).annotate(**{f"owned_{f}": Trim(f) for f in fields})
        conflict = Q()
        for field in fields:
            conflict |= Q(**{f"owned_{field}__in": aliases})
        if (owners.filter(conflict).exists()
                or any(str(getattr(eans, field) or "").strip() in aliases
                       for field in fields if field not in {"main_ean_jv", "reserved_jv"})
                or EANPool.objects.annotate(barcode=Trim("ean")).filter(barcode__in=aliases)
                   .exclude(pk=pool.pk).exclude(status="free").exists()
                or EANUsage.objects.annotate(barcode=Trim("ean__ean")).filter(barcode__in=aliases).exists()):
            raise StageReadError("shopware_new_site_ean_or_stock_conflict")
        if IdempotencyRecord.objects.filter(
            idem_key__in=(f"product:{pilot.product_id}", f"article:{pilot.article.casefold()}", f"ean:{pilot.ean.zfill(14)}"),
        ).filter(Q(scope="shopware.stage.jv.inactive.scalar.once")
                 | Q(scope__startswith="marketplace-barcode-dispatch.")).exists():
            raise StageReadError("shopware_new_site_local_identity_already_claimed")
        try:
            allocation_model = apps.get_model("database", "TemuEanAllocation")
        except LookupError:
            allocation_model = None
        if allocation_model is not None and allocation_model.objects.filter(temu_ean__in=aliases).exists():
            raise StageReadError("shopware_new_site_ean_reserved_for_temu")
        if any(model.objects.annotate(barcode=Trim("ean")).filter(barcode__in=aliases).exists()
               for model in (OttoPublication, OttoProductJV, OttoProductXL, HoodApiResponseJV,
                             HoodApiResponseXL, HoodProductSnapshot, KauflandPublication, KauflandCatalogProduct)):
            raise StageReadError("shopware_new_site_prior_marketplace_ean_claim")
        ebay = Q(source_barcode__in=aliases)
        for alias in aliases:
            ebay |= Q(legacy_ean_to_variation_sku__has_key=alias)
        if EbayListing.objects.annotate(source_barcode=Trim("source_ean")).filter(ebay).exists():
            raise StageReadError("shopware_new_site_prior_marketplace_ean_claim")
        if ImportedProduct.all_objects.annotate(barcode=Trim("ean"), src_barcode=Trim("source_ean_field"),
                                              article=Trim("source_model"), sku=Trim("source_sku")).filter(
            Q(barcode__in=aliases) | Q(src_barcode__in=aliases)
            | Q(article__iexact=pilot.article) | Q(sku__iexact=pilot.article)).exists():
            raise StageReadError("shopware_new_site_local_article_or_ean_conflict")


def _preconditions(reader, pilot, refs, recipe):
    selected = [item for item in recipe.storefronts if item.key in recipe.selected_keys]
    targets = read_stage_site_targets(reader, {item.key: item.domain for item in selected})
    by_key = {item.binding.site_key: item for item in targets}
    for item in selected:
        current = by_key.get(item.key)
        if current is None or (current.binding.target.sales_channel_id,
                               current.binding.target.currency_id, current.currency_code) != (
                               item.channel_id, item.currency_id, item.currency):
            raise StageReadError("shopware_new_site_storefront_unverified")
    base = by_key.get(pilot.site_key)
    if base is None or (base.binding.target.instance_key, base.binding.target.sales_channel_id,
                        base.binding.target.language_id, base.binding.target.currency_id,
                        base.locale_code, base.currency_code) != (
                            "shopware-stage-jv", pilot.sales_channel_id, pilot.language_id,
                            pilot.currency_id, pilot.locale_code, pilot.currency_code):
        raise StageReadError("shopware_new_site_base_target_unverified")
    bearer = reader._token()
    tax = reader._detail_with_bearer(bearer, Resource.TAX, refs.tax_id)
    manufacturer = reader._detail_with_bearer(bearer, Resource.MANUFACTURER, refs.manufacturer_id)
    delivery = reader._detail_with_bearer(bearer, Resource.DELIVERY_TIME, refs.delivery_time_id)
    if (tax.get("id") != refs.tax_id or type(tax.get("taxRate")) not in (int,float,Decimal)
            or Decimal(str(tax["taxRate"])) != refs.expected_tax_rate
            or manufacturer.get("id") != refs.manufacturer_id or manufacturer.get("name") != "JVMOEBEL"
            or delivery.get("id") != refs.delivery_time_id
            or type(delivery.get("min")) is not int or type(delivery.get("max")) is not int
            or (delivery["min"], delivery["max"], delivery.get("unit")) !=
                (refs.delivery_min, refs.delivery_max, refs.delivery_unit)):
        raise StageReadError("shopware_new_site_tax_delivery_manufacturer_unverified")
    for category in recipe.categories:
        item = reader._detail_with_bearer(bearer, Resource.CATEGORY, category)
        if item.get("id") != category or item.get("active") is not True:
            raise StageReadError("shopware_new_site_category_unverified")
    for _, media in recipe.ordered_media:
        item = reader._detail_with_bearer(bearer, Resource.MEDIA, media)
        if (item.get("id") != media or item.get("hasFile") is not True
                or item.get("mimeType") not in ("image/jpeg", "image/png", "image/webp")):
            raise StageReadError("shopware_new_site_media_unverified")
    if (_exact_product_http(pilot, bearer) is not None
            or _search_total(bearer, Resource.PRODUCT, field="productNumber", value=pilot.article)
            or any(_search_total(bearer, Resource.PRODUCT, field="ean", value=ean)
                   for ean in _equivalent_eans(pilot.ean))):
        raise StageReadError("shopware_new_site_remote_identity_not_absent")


def _load_policy(request):
    raw = os.getenv("JV_SHOPWARE_STAGE_NEW_SITE_PIN", "")
    if not raw or len(raw) > 30000:
        raise ValueError
    policy = json.loads(raw, object_pairs_hook=_unique_fields)
    if (not isinstance(policy, dict) or set(policy) != {
            "pilot", "mappings", "recipe", "valid_from", "valid_until", "request_sha256", "ownership"
        } or not isinstance(policy["request_sha256"], str) or not _DIGEST.fullmatch(policy["request_sha256"])):
        raise ValueError
    begin, end = (datetime.fromisoformat(policy[key]) for key in ("valid_from", "valid_until"))
    if begin.utcoffset() is None or end.utcoffset() is None or not (timedelta(0) < end-begin <= timedelta(hours=1)):
        raise ValueError
    owner = policy["ownership"]
    if (type(owner) is not dict or set(owner) != {"kid_id", "pool_id", "reserved_by"}
            or any(type(owner[k]) is not int or not (0 < owner[k] < 2**53) for k in ("kid_id", "pool_id"))
            or not isinstance(owner["reserved_by"], str) or not (1 <= len(owner["reserved_by"]) <= 150)
            or not owner["reserved_by"].strip() or owner["reserved_by"].startswith("warehub:temu")):
        raise ValueError
    pilot = LocalizedPilot(**policy["pilot"])
    if pilot.site_key != request.query_params.get("site_key") or not legacy_jv_write_blocked("JV", pilot.site_key):
        raise PermissionError
    return policy, owner, pilot, begin, end


def _claim_keys(pilot):
    return (f"product:{pilot.product_id}", f"article:{pilot.article.casefold()}", f"ean:{pilot.ean.zfill(14)}")


def _claim_rows(pilot):
    from database.models import IdempotencyRecord
    return IdempotencyRecord.objects.filter(scope="shopware.stage.jv.inactive.scalar.once",
                                            idem_key__in=_claim_keys(pilot))


def _result(pilot):
    return {"origin": "NEW_SITE", "product_id": pilot.product_id,
            "activation_allowed": False, "deferred": ["categories", "media_and_cover", "channel_visibility"]}


def _verify_existing_claim(*, pilot, expected, read, claim):
    from django.db import transaction
    digest = hashlib.sha256(_exact_json(expected).encode("utf-8")).hexdigest()
    rows = _claim_rows(pilot)
    matches = list(rows.values("request_hash", "state", "response_payload", "updated_at"))
    if len(matches) != 3 or any(
            row["request_hash"] != digest or row["state"] not in ("processing", "unknown", "new_site_verified")
            or any(row["response_payload"].get(k) != v for k, v in claim.items()) for row in matches):
        raise StageReadError("shopware_new_site_recovery_claim_mismatch")
    if any(row["state"] == "processing" and row["updated_at"] > datetime.now(timezone.utc) - timedelta(minutes=2)
           for row in matches):
        raise StageReadError("shopware_new_site_send_still_running")
    reader = ShopwareStageReader(read, enabled=True)
    bearer = reader._token()
    actual = _exact_product_http(pilot, bearer)
    if not matching_new_site_readback(expected, actual) or _search_total(
            bearer, Resource.VISIBILITY, field="productId", value=pilot.product_id) != 0:
        raise StageReadError("shopware_new_site_outcome_still_unknown")
    with transaction.atomic(durable=True):
        updated = rows.filter(request_hash=digest, state__in=("processing", "unknown", "new_site_verified"),
                              response_payload__contains=claim).update(
                                  state="new_site_verified", error_code="", response_payload=claim | _result(pilot))
        if updated != 3:
            raise StageReadError("shopware_new_site_recovery_claim_changed")


def preview_new_site(request):
    from django.middleware.csrf import get_token
    from database.models import ProductAttributes
    from .shopware_stage_workbench import _admin_read

    def reply(data, status=200):
        return Response(data, status=status, headers={"Cache-Control": "no-store"})
    if os.getenv("APP_ENV") != "stage" or os.getenv("JV_SHOPWARE_STAGE_NEW_SITE_ENABLED") != "1":
        return reply({"code": "shopware_new_site_disabled"}, 503)
    if not _admin_read(request):
        return reply({"code": "shopware_new_site_admin_required"}, 403)
    try:
        policy, owner, pilot, begin, end = _load_policy(request)
        if request.query_params.get("kid_id") != str(owner["kid_id"]):
            raise PermissionError
        claims = list(_claim_rows(pilot).values("state", "response_payload"))
        rows = [row["state"] for row in claims]
        phase = ("verified" if len(rows) == 3 and all(state == "new_site_verified" for state in rows)
                 else "review" if rows else "ready" if begin <= datetime.now(timezone.utc) < end else "closed")
        recipe = parse_completion_recipe(policy["recipe"], pilot=pilot)
        stock = ProductAttributes.objects.filter(kid_id=owner["kid_id"], kid__account="JV", kid__archived=False).values_list("quantity", flat=True).first()
        if phase in ("review", "verified"):
            snapshots = [row["response_payload"] for row in claims]
            if len(snapshots) != 3 or any(row.get("origin") != "NEW_SITE"
                    or row.get("owner_policy_digest") != policy["request_sha256"]
                    or row.get("approved_stock") != snapshots[0].get("approved_stock") for row in snapshots):
                raise ValueError
            stock = snapshots[0].get("approved_stock")
        if type(stock) is not int or not 0 <= stock <= 10_000_000:
            raise ValueError
        return reply({"kid_id": owner["kid_id"], "article": pilot.article, "ean": pilot.ean,
                      "stock": stock, "currency": pilot.currency_code, "phase": phase,
                      "storefronts": sorted(entry.key for entry in recipe.storefronts), "category_count": len(recipe.categories),
                      "photo_count": len(recipe.ordered_media), "csrf_token": get_token(request._request)})
    except (PermissionError, ValueError, TypeError, AttributeError):
        return reply({"code": "shopware_new_site_preview_unavailable"}, 403)


def apply_new_site_create(request):
    if os.getenv("APP_ENV") != "stage" or os.getenv("JV_SHOPWARE_STAGE_NEW_SITE_ENABLED") != "1":
        return Response({"code": "shopware_new_site_disabled"}, status=503)
    if not stage_admin_with_csrf(request):
        return Response({"code": "shopware_new_site_admin_origin_csrf_required"}, status=403)
    if type(request.data) is not dict or set(request.data) not in ({"shopware_new_site_create"}, {"shopware_new_site_reconcile"}):
        return Response({"code": "shopware_new_site_exclusive_envelope_required"}, status=422)
    recover = "shopware_new_site_reconcile" in request.data
    source = request.data["shopware_new_site_reconcile" if recover else "shopware_new_site_create"]
    try:
        policy, owner, pilot, begin, end = _load_policy(request)
        if type(source) is not dict or not {"kid_id", "storefronts"} <= source.keys():
            raise ValueError
        if "category_ids" in source or "media_ids" in source or type(source["kid_id"]) is not int or source["kid_id"] != owner["kid_id"]:
            raise PermissionError
        if not recover and not begin <= datetime.now(timezone.utc) < end:
            raise PermissionError
        recipe = parse_completion_recipe(policy["recipe"], pilot=pilot, selected_keys=source["storefronts"])
        source = source | {"category_ids": sorted(recipe.categories), "media_ids": [asset for _, asset in recipe.ordered_media]}
        active_sites = {item["site_key"] for item in jv_site_catalog(lambda key: key)}
        if pilot.site_key != request.query_params.get("site_key") or not legacy_jv_write_blocked("JV", pilot.site_key):
            return Response({"code": "shopware_new_site_scope_or_legacy_fence_denied"}, status=403)
        bindings = policy["mappings"]
        refs = ScalarCreateMappings(**{**bindings, "expected_tax_rate": _decimal(bindings.get("expected_tax_rate"))})
        signed = {**{k: v for k, v in policy.items() if k != "request_sha256"}, "new_site": source}
        if not hmac.compare_digest(approved_payload_hash(signed), policy["request_sha256"]):
            return Response({"code": "shopware_new_site_request_not_owner_approved"}, status=403)
        expected = new_site_body(source, pilot=pilot, mappings=refs)
        if (pilot.site_key not in recipe.selected_keys or not set(recipe.selected_keys) <= active_sites
                or sorted(recipe.categories) != source["category_ids"]
                or [asset for _, asset in recipe.ordered_media] != source["media_ids"]):
            raise ValueError
        payload = _exact_json(expected).encode("utf-8")
        read = _credentials("JV_SHOPWARE_STAGE_READ")
        if not all((read.client_id, read.client_secret)):
            raise ValueError
        if not recover:
            write = _credentials("JV_SHOPWARE_STAGE_WRITE")
            if not all((write.client_id, write.client_secret)) or read.client_id == write.client_id:
                raise ValueError
        claim = {"origin": "NEW_SITE", "approved_stock": source["stock"], "owner_policy_digest": policy["request_sha256"],
                 "owner_recipe_digest": approved_payload_hash(policy["recipe"]),
                 "storefront_keys": list(recipe.selected_keys)}
    except PermissionError:
        return Response({"code": "shopware_new_site_scope_or_legacy_fence_denied"}, status=403)
    except (TypeError, ValueError, AttributeError, InvalidOperation):
        return Response({"code": "shopware_new_site_fields_or_bindings_unverified"}, status=422)
    from django.db import OperationalError, transaction

    try:
        if recover:
            _verify_existing_claim(pilot=pilot, expected=expected, read=read, claim=claim)
            return Response({**_result(pilot), "state": "inactive_scalar_confirmed"})
        with transaction.atomic():
            _current_local_ownership(source, pilot, owner)
        reader = ShopwareStageReader(read, enabled=True)
        _preconditions(reader, pilot, refs, recipe)
        bearer = _write_access_token(write)
        if datetime.now(timezone.utc) >= end:
            raise StageReadError("shopware_new_site_pin_expired")
        records = _reserve(pilot, payload, approved_policy_digest=policy["request_sha256"],
                           approved_recipe_digest=approved_payload_hash(policy["recipe"]),
                           storefront_keys=recipe.selected_keys,
                           validate_local=lambda: _current_local_ownership(source, pilot, owner),
                           claim_evidence={"origin": "NEW_SITE", "approved_stock": source["stock"]})
        result = _result(pilot) | claim
        try:
            _exact_product_http(pilot, bearer, payload=payload)
            actual = _exact_product_http(pilot, bearer)
            visible = _search_total(bearer, Resource.VISIBILITY, field="productId", value=pilot.product_id)
            if not matching_new_site_readback(expected, actual) or visible != 0:
                raise StageReadError("shopware_new_site_readback_unverified")
        except StageReadError:
            _terminal(records, state="unknown", error="shopware_new_site_outcome_unknown", response=result)
            return Response({"code": "shopware_new_site_outcome_unknown", "automatic_retry": False}, status=409)
        # Keep shared legacy product/article/EAN dedup, but never qualify these
        # rows for the legacy completion/toggle's state='completed' checks.
        _terminal(records, state="new_site_verified", response=result)
        return Response({**_result(pilot), "state": "inactive_scalar_confirmed"}, status=201)
    except StageReadError as exc:
        return Response({"code": str(exc)}, status=409)
    except OperationalError:
        return Response({"code": "shopware_new_site_database_unavailable", "automatic_retry": False}, status=503)
