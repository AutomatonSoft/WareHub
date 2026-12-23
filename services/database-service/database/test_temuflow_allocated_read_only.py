"""Exact existing-allocation authorization; no live provider or database writes."""
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIRequestFactory

from .temuflow_allocated_inventory import TemuAllocatedInventoryAPIView


_ENV = {
    "APP_ENV": "stage",
    "WAREHUB_TEMU_V16_ALLOCATED_READ_ONLY_ENABLED": "1",
    "WAREHUB_TEMU_EAN_ALLOCATOR_ENABLED": "0",
    "WAREHUB_TEMU_V16_BARCODE_GUARD_ENABLED": "0",
    "WAREHUB_TEMU_PERMANENT_HELD_TEST_ENABLED": "0",
    "WAREHUB_TEMU_V16_KID_ID": "4510",
    "WAREHUB_TEMU_V16_POOL_ID": "13",
    "WAREHUB_TEMU_V16_SOURCE_EAN": "4062292005305",
    "WAREHUB_TEMU_V16_POOL_EAN": "4071489360417",
}
_TEST_TOKEN = "test_only_existing_allocation_auth_token"


@override_settings(ORCHESTRATOR_SERVICE_AUTH_TOKEN="test-only-service", ORCHESTRATOR_SERVICE_ALLOWED_HOSTS=["testserver"],
                   ALLOWED_HOSTS=["testserver"])
class ExistingAllocationReadOnlyTests(SimpleTestCase):
    def setUp(self):
        self.view = TemuAllocatedInventoryAPIView()
        self.factory = APIRequestFactory()
        self.directory = Path(tempfile.mkdtemp(prefix="warehub-read-only-auth-test-"))
        self.directory.chmod(0o700)
        path = self.directory / "local-test-key"
        path.write_text(_TEST_TOKEN, encoding="ascii")
        path.chmod(0o400)
        self.env = _ENV | {"TEMUFLOW_JV_ELIGIBILITY_TOKEN_FILE": str(path)}

    def request(self, token=_TEST_TOKEN, *, service="test-only-service"):
        return self.factory.get("/", HTTP_X_WAREHUB_SERVICE_TOKEN=service,
                                HTTP_X_WAREHUB_TEMUFLOW_ELIGIBILITY_TOKEN=token)

    def test_exact_get_authorized_with_allocator_off(self):
        request = self.request()
        with patch.dict(os.environ, self.env):
            permission = self.view.permission_classes[0]()
            self.assertTrue(permission.has_permission(request, self.view))
            self.assertTrue(self.view._authorized(request, 4510, existing_only=True))
            self.assertFalse(self.view._authorized(request, 4510))  # POST and free-pool preview
            self.assertFalse(self.view._authorized(request, 4511, existing_only=True))
            self.assertFalse(self.view._authorized(self.request("wrong"), 4510, existing_only=True))
            self.assertFalse(permission.has_permission(self.request(service="wrong"), self.view))

    def test_mixed_write_modes_and_bad_pins_refused(self):
        for changes in ({"APP_ENV": "prod"}, {"WAREHUB_TEMU_EAN_ALLOCATOR_ENABLED": "1"},
                        {"WAREHUB_TEMU_PERMANENT_HELD_TEST_ENABLED": "1"},
                        {"WAREHUB_TEMU_V16_BARCODE_GUARD_ENABLED": "1"},
                        {"WAREHUB_TEMU_V16_POOL_ID": "0"}, {"WAREHUB_TEMU_V16_POOL_EAN": "invalid"},
                        {"WAREHUB_TEMU_V16_SOURCE_EAN": "invalid"},
                        {"WAREHUB_TEMU_V16_ALLOCATED_READ_ONLY_ENABLED": "unknown"}):
            with self.subTest(changes=changes), patch.dict(os.environ, self.env | changes):
                self.assertFalse(self.view._authorized(self.request(), 4510, existing_only=True))
                self.assertFalse(self.view._authorized(self.request(), 4510))

    def test_default_old_allocator_gate_unchanged(self):
        with patch.dict(os.environ, self.env | {"WAREHUB_TEMU_V16_ALLOCATED_READ_ONLY_ENABLED": "0"}):
            self.assertFalse(self.view._authorized(self.request(), 4510, existing_only=True))
        legacy = {"WAREHUB_TEMU_V16_ALLOCATED_READ_ONLY_ENABLED": "0",
                  "WAREHUB_TEMU_EAN_ALLOCATOR_ENABLED": "1", "WAREHUB_TEMU_V16_BARCODE_GUARD_ENABLED": "1"}
        with patch.dict(os.environ, self.env | legacy):
            self.assertTrue(self.view._authorized(self.request(), 4510, existing_only=True))
            self.assertTrue(self.view._authorized(self.request(), 4510))

    def test_wrong_persisted_allocation_never_reaches_database(self):
        base = {"pool_id": 13, "source_ean": "4062292005305", "temu_ean": "4071489360417"}
        with patch.dict(os.environ, self.env):
            for mismatch in ({"pool_id": 14}, {"source_ean": "4071489360417"}, {"temu_ean": "4062292005305"}):
                with self.subTest(mismatch=mismatch), self.assertRaises(ValueError):
                    self.view._snapshot(4510, SimpleNamespace(**(base | mismatch)))
            with self.assertRaises(ValueError):
                self.view._snapshot(4511, SimpleNamespace(**base))
