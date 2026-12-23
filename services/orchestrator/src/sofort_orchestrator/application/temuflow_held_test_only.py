"""One exact permanently held Stage test. No browser route or sender."""
from __future__ import annotations

import fcntl
import hashlib
import hmac
import json
import os
import re
import stat
import sys
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from ..api.temuflow_authoring_routes import AuthoringDraft
from ..domain.temuflow import TemuflowDraft, valid_gtin
from ..infra.temuflow_authoring_store import STORE, load
from ..infra.temuflow_catalog import (
    Category, _OBSERVED_VERSION, _OBSERVED_PROJECTION_SHA256, _validate_observed_schema, read_catalog,
)
from ..infra.temuflow_frozen_submission import _freeze
from ..infra.temuflow_journal_provision import JOURNAL, LOCK_NAME
from ..infra.temuflow_warehub_identity import recheck_jv_employee
from ..infra.settings import private_setting_file, settings
from .temuflow_intake_entitlement import VerifiedWareHubActor
from .temuflow_pending_admission import PendingIntakeAdmission

KID = 4510
SOURCE_EAN = "4062292005305"
REVISION = 5
CAT = "12145"
POWER = "1764971"
POWER_VID = "36627"
RULES_RECEIPT = "0a4d60a139f0248fe4fe9b853f51ffc0968574486d1cc2fb1770894863d219e2"
HEX = re.compile(r"^[a-f0-9]{64}$")
MARKER = ".held-test-4510-admitted"


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _require(ok):
    if not ok:
        raise ValueError("Exact permanent held-test evidence is unavailable")


def parse_pin(raw: str, expected_sha: str, *, now: datetime) -> dict:
    def unique(pairs):
        result = dict(pairs)
        _require(len(result) == len(pairs))
        return result

    _require(isinstance(raw, str) and len(raw) <= 4096 and HEX.fullmatch(expected_sha)
             and hmac.compare_digest(digest(raw.encode()), expected_sha))
    pin = json.loads(raw, object_pairs_hook=unique)
    fields = {"intent", "permanent_reservation", "actor_id", "kid", "source_ean", "revision",
              "seller", "source", "namespace", "account", "category_id", "available_quantity", "target_ean", "pool_id",
              "saved_draft_sha256", "typed_draft_sha256", "photo_url_sha256", "photo_content_sha256",
              "observed_version", "observed_projection_sha256", "rules_receipt_sha256",
              "valid_from", "valid_until"}
    _require(type(pin) is dict and set(pin) == fields and _freeze(pin).decode() == raw)
    _require(pin["intent"] == "PERMANENT_HELD_TEST_ONLY" and pin["permanent_reservation"] is True
             and type(pin["kid"]) is int and pin["kid"] == KID
             and type(pin["revision"]) is int and pin["revision"] == REVISION
             and pin["source_ean"] == SOURCE_EAN and pin["account"] == "JV" and pin["source"] == "warehub"
             and pin["category_id"] == CAT and type(pin["available_quantity"]) is int
             and pin["available_quantity"] == 1 and pin["observed_version"] == _OBSERVED_VERSION
             and pin["observed_projection_sha256"] == _OBSERVED_PROJECTION_SHA256
             and pin["rules_receipt_sha256"] == RULES_RECEIPT)
    _require(type(pin["pool_id"]) is int and 0 < pin["pool_id"] < 2**63
             and type(pin["target_ean"]) is str and re.fullmatch(r"[0-9]{13}", pin["target_ean"])
             and valid_gtin(pin["target_ean"]) and set(pin["target_ean"]) != {"0"}
             and pin["target_ean"] != SOURCE_EAN)
    for field in ("saved_draft_sha256", "typed_draft_sha256", "photo_url_sha256", "photo_content_sha256"):
        _require(isinstance(pin[field], str) and HEX.fullmatch(pin[field]))
    for field in ("seller", "namespace"):
        _require(isinstance(pin[field], str) and re.fullmatch(r"[A-Za-z0-9._-]{1,64}", pin[field]))
    _require(type(pin["actor_id"]) is str and str(UUID(pin["actor_id"])) == pin["actor_id"]
             and UUID(pin["actor_id"]).int != 0)
    _window(pin, now)
    return pin


def _window(pin, now):
    start, end = (datetime.fromisoformat(pin[k]) for k in ("valid_from", "valid_until"))
    _require(start.utcoffset() is not None and end.utcoffset() is not None
             and start <= now < end and end - start <= timedelta(hours=1))


def typed_saved_draft(saved: dict) -> TemuflowDraft:
    """Convert the exact saved authoring form using the same explicit typed units."""
    row = AuthoringDraft.model_validate(saved)
    def integer(value):
        _require(re.fullmatch(r"[0-9]{1,12}", value.strip()))
        return int(value)
    def minor(value):
        match = re.fullmatch(r"([0-9]{1,9})(?:\.([0-9]{1,2}))?", value.strip())
        _require(match is not None)
        return int(match[1]) * 100 + int((match[2] or "").ljust(2, "0"))
    _require(row.category_id == CAT and row.country.strip().upper() == "DE"
             and len(row.photos) == 1 and row.attribute_values == {POWER: "Use Without Electricity"})
    draft = TemuflowDraft.model_validate({
        "operation": "create", "title": row.title, "description": row.description,
        "category_id": row.category_id, "images": row.photos, "country_of_origin": row.country.strip().upper(),
        "attributes": [{"key": key, "values": [value]} for key, value in row.attribute_values.items()],
        "source_price": {"amount_minor": minor(row.gross), "vat_rate_bps": minor(row.vat),
                         "currency": "EUR", "tax_basis": "gross", "type": "retail"},
        "packages": [{"dimensions_mm": {key: integer(getattr(row, key)) for key in ("length", "width", "height")},
                      "weight_g": integer(row.weight)}],
        "variations": [{"name": row.variation_name, "value": row.variation_value}],
        "fulfillment": {"market": "DE", "availability_type": "in_stock",
                        "handling_days": integer(row.handling), "transit_min_days": integer(row.min),
                        "transit_max_days": integer(row.max), "handling_day_type": row.handling_type,
                        "transit_day_type": row.transit_type},
    })
    _require(draft.description is not None and draft.title is not None)
    return draft


def bound_draft(pin, revision, saved):
    _require(revision == REVISION and isinstance(saved, dict)
             and hmac.compare_digest(digest(_freeze(saved)), pin["saved_draft_sha256"]))
    draft = typed_saved_draft(saved)
    _require(hmac.compare_digest(digest(_freeze(draft.model_dump(exclude_unset=True))), pin["typed_draft_sha256"])
             and hmac.compare_digest(digest(draft.images[0].encode()), pin["photo_url_sha256"]))
    return draft


def verify_observed(row: dict, draft: TemuflowDraft) -> None:
    """The actual digest-pinned observed graph only. It never marks the schema verified."""
    category = Category.model_validate(row)
    _validate_observed_schema(category)
    schema = category.observed_schema
    _require(schema is not None and category.category_id == CAT and not category.selectable
             and category.draft_selectable and category.schema_version is None)
    props = {a.template_pid: a for a in schema.attributes}
    given = {a.key: a.values for a in draft.attributes or []}
    _require(given == {POWER: ["Use Without Electricity"]} and len(draft.attributes or []) == 1)
    options = [o for o in props[POWER].options if o.label == given[POWER][0]]
    _require(len(options) == 1 and options[0].vid == POWER_VID)
    applicable = {key for key, a in props.items() if a.required and (key == POWER
        or any(POWER_VID in (o.parent_vids or []) for o in a.options or []))}
    _require(applicable == set(given))


def verify_photo(url, content_sha):
    """Check exact existing Stage media bytes; no credentials, redirects or upload."""
    parsed = urlsplit(url)
    _require(parsed.scheme == "https" and parsed.hostname == "mediawarehub.veloxdesk.com"
             and parsed.port in (None, 443) and parsed.username is None and parsed.password is None
             and not parsed.query and not parsed.fragment
             and re.fullmatch(r"/warehub/stage/images/[A-Za-z0-9._-]+", parsed.path))
    deadline, total, image = monotonic() + 8, 0, hashlib.sha256()
    with httpx.Client(trust_env=False, follow_redirects=False, verify=True, timeout=4) as client:
        with client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as reply:
            _require(reply.status_code == 200 and reply.headers.get("content-encoding", "identity") == "identity"
                     and reply.headers.get("content-type", "").partition(";")[0] in
                     {"image/jpeg", "image/png", "image/webp"})
            for part in reply.iter_raw(chunk_size=65536):
                total += len(part)
                _require(total <= 20 * 1024 * 1024 and monotonic() < deadline)
                image.update(part)
    _require(total > 0 and hmac.compare_digest(image.hexdigest(), content_sha))


def reserve_once(path: Path, pin_sha: str) -> None:
    """Spend the local admission before the first allocation POST, even on lost reply."""
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as out:
        out.write(pin_sha + "\n")
        out.flush()
        os.fsync(out.fileno())
    folder = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


def main():
    # No user-provided KID, actor, path or typed draft. Ordinary public intake stays off.
    if (len(sys.argv) != 1 or settings.app_env != "stage"
            or os.getenv("TEMUFLOW_PERMANENT_HELD_TEST_ENABLED") != "1"
            or settings.temuflow_pending_enabled or settings.temuflow_v16_kid_id != str(KID)
            or settings.temuflow_record_only_worker_enabled or settings.temuflow_record_only_send_enabled
            or settings.temuflow_mock_enabled or settings.temuflow_record_only_api_key
            or os.getenv("TEMUFLOW_RECORD_ONLY_API_KEY_FILE") or not settings.temuflow_jv_eligibility_token
            or Path(settings.temuflow_pending_store_path) != JOURNAL):
        raise SystemExit("Permanent Stage held test is disabled")
    from ..api.temuflow_pending_routes import (
        _read_configured_policy, _open_existing_store, _pending_exists,
        _inventory, _authoritative_allocation_eligible, allocated_inventory,
    )
    from ..infra.http_client import HttpClient
    try:
        pin_sha = os.getenv("TEMUFLOW_PERMANENT_HELD_TEST_PIN_SHA256", "")
        pin = parse_pin(private_setting_file("TEMUFLOW_PERMANENT_HELD_TEST_PIN_FILE", limit=4096),
                        pin_sha, now=datetime.now(timezone.utc))
        policy = _read_configured_policy(allow_disabled=True)
        _require((policy.seller, policy.source, policy.namespace, policy.account, policy.policy_id)
                 == (pin["seller"], pin["source"], pin["namespace"], "JV", pin_sha))
        policy = replace(policy, enabled=True)  # only this operator CLI, not the running API
        identity = pin["actor_id"], KID, SOURCE_EAN
        fd = os.open(JOURNAL.parent / LOCK_NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                     and not info.st_mode & 0o077 and info.st_nlink == 1)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with closing(_open_existing_store(JOURNAL)) as db:
                _require(not _pending_exists(db, policy.seller, KID) and not (JOURNAL.parent / MARKER).exists())
                draft = bound_draft(pin, *load(STORE, identity))
                _require(recheck_jv_employee(pin["actor_id"], api_token=settings.temuflow_jv_eligibility_token,
                                             app_env="stage"))
                _require(os.getenv("TEMUFLOW_CATALOG_READ_ENABLED") == "1"
                         and os.getenv("TEMUFLOW_CATALOG_JV_POLICY_SELLER") == policy.seller
                         and os.getenv("TEMUFLOW_CATALOG_JV_SELLER_ID") == "1")
                tree = read_catalog(key=private_setting_file("TEMUFLOW_CATALOG_KEY_FILE", limit=515),
                                    seller_id="1")
                row, = [r for r in tree["categories"] if r["category_id"] == CAT]
                verify_observed(row, draft)
                verify_photo(draft.images[0], pin["photo_content_sha256"])
                http = HttpClient(4, 0)
                try:
                    inventory = _inventory(http, KID)
                    _require(inventory.get("schema") == "warehub-inventory-v1" and inventory.get("kid_id") == KID
                             and inventory.get("account") == "JV"
                             and type(inventory.get("available_quantity")) is int
                             and inventory["available_quantity"] == pin["available_quantity"]
                             and type(inventory.get("eans")) is list
                             and all(type(ean) is str for ean in inventory["eans"])
                             and SOURCE_EAN in inventory["eans"])
                    _require(_authoritative_allocation_eligible(http, KID, SOURCE_EAN))
                    # Recheck the immutable saved revision and current employee at the last boundary.
                    _require(recheck_jv_employee(pin["actor_id"], api_token=settings.temuflow_jv_eligibility_token,
                                                 app_env="stage"))
                    bound_draft(pin, *load(STORE, identity))
                    _window(pin, datetime.now(timezone.utc))
                    reserve_once(JOURNAL.parent / MARKER, pin_sha)

                    def allocate(kid):
                        result = allocated_inventory(http, kid, source_ean=SOURCE_EAN,
                            expected_quantity=pin["available_quantity"], expected_pool_id=pin["pool_id"],
                            expected_target_ean=pin["target_ean"])
                        _require(type(result.get("available_quantity")) is int
                                 and result["available_quantity"] == pin["available_quantity"]
                                 and result.get("allocation", {}).get("temu_ean") == pin["target_ean"])
                        return result

                    # Actor is reconstructed only after current authoritative employee decision,
                    # and the root-protected pin is bound to the very same saved actor/KID.
                    actor = VerifiedWareHubActor(UUID(pin["actor_id"]), "approved")
                    pending = PendingIntakeAdmission(policy=policy, read_authoritative_inventory=allocate).admit(
                        db, actor=actor, kid=KID, selected_ean=SOURCE_EAN,
                        draft_input=draft.model_dump(exclude_unset=True))
                finally:
                    http.close()
            print(json.dumps({"intent": pin["intent"], "kid": KID, "source_revision": pending.source_revision,
                              "owner_policy_id": pin_sha, "publication": False}, separators=(",", ":")))
        finally:
            os.close(fd)
    except Exception:
        raise SystemExit("Permanent held test unavailable; inspect exact journal before any further action") from None


if __name__ == "__main__":
    main()
