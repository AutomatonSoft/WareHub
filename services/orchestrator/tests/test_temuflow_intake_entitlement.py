import sqlite3

import pytest

from src.sofort_orchestrator.application.temuflow_intake_entitlement import VerifiedWareHubActor, allows_jv_intake
from src.sofort_orchestrator.application.temuflow_pending_admission import PendingIntakeAdmission, PendingIntakePolicy
from src.sofort_orchestrator.infra.temuflow_frozen_submission import FROZEN_SUBMISSION_SCHEMA
from test_temuflow_frozen_submission import DRAFT, EAN, SNAPSHOT


UID = "1fb1516a-6cb9-4221-a437-c5be88431992"
OTHER = "6da26104-31bd-4a36-9a9e-b3247b2cba53"
ACTOR = VerifiedWareHubActor.from_verified_auth_me({"id": UID, "status": "approved", "role": "user"})
BINDING = {"seller": "seller-jv", "source": "warehub", "account": "JV"}


def test_approved_employees_without_per_user_allowlist_but_only_jv():
    second = VerifiedWareHubActor.from_verified_auth_me({"id": OTHER, "status": "approved", "role": "admin"})
    assert allows_jv_intake(ACTOR, **BINDING)
    assert allows_jv_intake(second, **BINDING)
    for change in ({"seller": "*"}, {"source": ""}, {"account": "XL"}, {"account": None}):
        assert not allows_jv_intake(second, **(BINDING | change))


@pytest.mark.parametrize("reply", [
    {"id": UID, "status": "pending", "role": "admin"},
    {"login": "asserted", "status": "approved"},
    {"id": "0" * 32, "status": "approved"},
    {"id": UID, "status": "blocked", "role": "admin"},
])
def test_actor_must_be_verified_approved_backend_subject(reply):
    with pytest.raises(PermissionError):
        VerifiedWareHubActor.from_verified_auth_me(reply)


def test_same_authoritative_snapshot_account_checked_before_pending_write():
    database = sqlite3.connect(":memory:")
    try:
        database.execute(FROZEN_SUBMISSION_SCHEMA)
        current = SNAPSHOT | {"account": "XL"}
        policy = PendingIntakePolicy("pilot-policy", "seller-jv", "warehub", "wh-stage", "JV", "stage", True)
        admission = PendingIntakeAdmission(policy=policy, read_authoritative_inventory=lambda _: current)
        args = dict(actor=ACTOR, kid=123, selected_ean=EAN, draft_input=DRAFT)
        with pytest.raises(PermissionError):
            admission.admit(database, **args)
        current = SNAPSHOT | {"account": None}
        with pytest.raises(PermissionError):
            admission.admit(database, **args)
        assert database.execute("SELECT COUNT(*) FROM temuflow_frozen_submission").fetchone() == (0,)
        current = SNAPSHOT
        result = admission.admit(database, **args)
        assert admission.admit(database, **args) == result
        assert database.execute(
            "SELECT seller, submitted_by, owner_policy_id FROM temuflow_frozen_submission",
        ).fetchall() == [("seller-jv", UID, "pilot-policy")]
    finally:
        database.close()


@pytest.mark.parametrize("app_env,enabled,account", [
    ("stage", False, "JV"), ("prod", True, "JV"), ("", True, "JV"), ("stage", True, "XL"),
])
def test_no_inventory_read_when_policy_cannot_admit(app_env, enabled, account):
    def forbidden(*_):
        pytest.fail("Ineligible policy read inventory")
    policy = PendingIntakePolicy("pilot-policy", "seller-jv", "warehub", "wh-stage", account, app_env, enabled)
    admission = PendingIntakeAdmission(policy=policy, read_authoritative_inventory=forbidden)
    with pytest.raises(PermissionError):
        admission.admit(None, actor=ACTOR, kid=123, selected_ean=EAN, draft_input=DRAFT)
