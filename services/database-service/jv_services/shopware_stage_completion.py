"""Reachable Stage completion phases; every change is once and remains inactive."""
from datetime import UTC, datetime
import hashlib
import json

from django.db import IntegrityError, transaction
from rest_framework.response import Response

from database.models import IdempotencyRecord
from .shopware_stage_completion_steps import current_inactive, packet_and_readback
from .shopware_stage_completion_transport import scoped_request
from .shopware_stage_localized import _write_access_token
from .shopware_stage_read import ShopwareStageReader, StageReadError
from .shopware_stage_targets import read_stage_site_targets


_SCALAR = "shopware.stage.jv.inactive.scalar.once"
_PHASE = "shopware.stage.jv.inactive.completion.once"


def _scalar_rows(pilot, expected, recipe_digest, storefront_keys, *, locked=False):
    rows = IdempotencyRecord.objects.filter(
        scope=_SCALAR, state="completed", idem_key__in=[
            f"product:{pilot.product_id}", f"article:{pilot.article.casefold()}", f"ean:{pilot.ean.zfill(14)}",
        ],
    )
    if locked:
        rows = rows.select_for_update()
    selected = list(rows)
    if len(selected) != 3 or any(item.response_payload.get("owner_policy_digest") != expected
                                 or item.response_payload.get("owner_recipe_digest") != recipe_digest
                                 or item.response_payload.get("storefront_keys") != list(storefront_keys)
                                 for item in selected):
        raise StageReadError("shopware_exact_scalar_confirmation_required")
    return selected


def complete_shopware_stage_step(*, requested, recipe, pilot, read, write, approved_fingerprint, approved_recipe_digest) -> Response:
    if not isinstance(requested, str) or requested not in recipe.steps:
        return Response({"code": "shopware_completion_step_unknown"}, status=422)
    if not transaction.get_autocommit():
        return Response({"code": "shopware_completion_transaction_unavailable"}, status=503)
    prefix = f"{pilot.product_id}:"
    phase_key = prefix + requested
    prior = {prefix + step for step in recipe.steps[:recipe.steps.index(requested)]}
    row = None
    try:
        _scalar_rows(pilot, approved_fingerprint, approved_recipe_digest, recipe.selected_keys)
        if IdempotencyRecord.objects.filter(scope=_PHASE, idem_key=phase_key).exists():
            raise StageReadError("shopware_completion_step_already_claimed")
        verified = set(IdempotencyRecord.objects.filter(
            scope=_PHASE, idem_key__in=prior, state="completed", response_payload__owner_policy_digest=approved_fingerprint,
        ).values_list("idem_key", flat=True))
        if verified != prior:
            raise StageReadError("shopware_prior_association_confirmation_required")
        reader = ShopwareStageReader(read, enabled=True)
        target, = read_stage_site_targets(reader, {pilot.site_key: pilot.domain})
        if (target.binding.target.sales_channel_id, target.binding.target.language_id, target.binding.target.currency_id,
                target.locale_code, target.currency_code) != (
            pilot.sales_channel_id, pilot.language_id, pilot.currency_id, pilot.locale_code, pilot.currency_code,
        ):
            raise StageReadError("shopware_completion_target_unverified")
        bearer = _write_access_token(write)
        method, path, body, language, verify = packet_and_readback(requested, reader, bearer, pilot, recipe)
        digest = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
        with transaction.atomic(durable=True):
            _scalar_rows(pilot, approved_fingerprint, approved_recipe_digest, recipe.selected_keys, locked=True)
            row = IdempotencyRecord.objects.create(
                scope=_PHASE, idem_key=phase_key, request_hash=digest, state="processing",
                expires_at=datetime(9999, 1, 1, tzinfo=UTC),
            )
        scoped_request(path, method=method, pilot=pilot, bearer=bearer, language=language, payload=body)
        current_inactive(reader, pilot, bearer)
        if not verify():
            raise StageReadError("shopware_completion_readback_unverified")
        with transaction.atomic(durable=True):
            changed = IdempotencyRecord.objects.filter(pk=row.pk, state="processing").update(
                state="completed", response_payload={"owner_policy_digest": approved_fingerprint, "step": requested},
            )
            if changed != 1:
                raise StageReadError("shopware_completion_claim_changed")
            for item in _scalar_rows(pilot, approved_fingerprint, approved_recipe_digest, recipe.selected_keys, locked=True):
                progress = item.response_payload["association_progress"]
                progress[requested] = "confirmed"
                if progress.get("ordered_media") == progress.get("cover") == "confirmed":
                    progress["media_and_cover"] = "confirmed"
                if all(progress.get(f"main_category:{channel.channel_id}") == "confirmed" for channel in recipe.channels):
                    progress["main_categories"] = "confirmed"
                if all(progress.get(f"visibility:{channel.channel_id}") == "confirmed" for channel in recipe.channels):
                    progress["channel_visibility"] = "confirmed"
                item.response_payload["phase"] = ("inactive_recipe_verified" if all(
                    progress.get(step) == "confirmed" for step in recipe.steps
                ) else "inactive_associations_in_progress")
                item.save(update_fields=["response_payload", "updated_at"])
    except IntegrityError:
        return Response({"code": "shopware_completion_step_already_claimed"}, status=409)
    except (StageReadError, TypeError, ValueError) as exc:
        if row is not None:
            IdempotencyRecord.objects.filter(pk=row.pk, state="processing").update(
                state="unknown", error_code="shopware_completion_outcome_unknown",
            )
            return Response({"code": "shopware_completion_outcome_unknown", "activation_allowed": False}, status=409)
        return Response({"code": str(exc) if isinstance(exc, StageReadError) else "shopware_completion_preflight_blocked",
                         "activation_allowed": False}, status=409)
    return Response({"provider": "shopware-stage", "confirmed_step": requested, "activation_allowed": False})
