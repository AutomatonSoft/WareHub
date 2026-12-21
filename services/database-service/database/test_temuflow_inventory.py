from types import SimpleNamespace
import os
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIRequestFactory

from .temuflow_views import TemuflowInventoryAPIView
from .temuflow_stock_sync import enqueue_temuflow_stock_after_commit


@override_settings(
    ORCHESTRATOR_SERVICE_AUTH_TOKEN="mock-inventory",
    ORCHESTRATOR_SERVICE_ALLOWED_HOSTS=["testserver"],
    ALLOWED_HOSTS=["testserver"],
)
class TemuflowInventoryTests(SimpleTestCase):
    def setUp(self):
        self.request_factory = APIRequestFactory()
        self.view = TemuflowInventoryAPIView.as_view()

    def test_only_internal_service_can_read(self):
        response = self.view(self.request_factory.get("/"), pk=42)
        self.assertEqual(response.status_code, 403)

    @patch("database.temuflow_views.Ean")
    @patch("database.temuflow_views.ProductAttributes")
    @patch("database.temuflow_views.get_object_or_404")
    def test_uses_manual_quantity_without_adjustment(self, get_kid, attributes, ean):
        get_kid.return_value = SimpleNamespace(pk=42, place="-3", archived=True, in_transit=True, stock_status="out")
        ean.objects.filter.return_value.values.return_value.first.return_value = {"temu": None, "jv": "4069943933444"}
        request = self.request_factory.get("/", HTTP_X_WAREHUB_SERVICE_TOKEN="mock-inventory")

        for quantity in (0, 5, 20, 100, None):
            with self.subTest(quantity=quantity):
                attributes.objects.filter.return_value.values.return_value.first.return_value = {"quantity": quantity}
                response = self.view(request, pk=42)
                self.assertEqual(response.data, {
                    "kid_id": 42, "eans": ["4069943933444"],
                    "recorded_quantity": quantity, "available_quantity": quantity,
                })

    @patch("database.temuflow_stock_sync.transaction.on_commit")
    @patch("database.temuflow_stock_sync.requests.post")
    def test_queue_notification_runs_only_after_commit(self, post, on_commit):
        changes = [{"field": "attributes.quantity", "before": 5, "after": 0}]
        with patch.dict(os.environ, {"TEMUFLOW_STOCK_SYNC_ORCHESTRATOR_URL": ""}):
            enqueue_temuflow_stock_after_commit(42, changes)
        on_commit.assert_not_called()
        with patch.dict(os.environ, {"TEMUFLOW_STOCK_SYNC_ORCHESTRATOR_URL": "http://orchestrator.test"}):
            enqueue_temuflow_stock_after_commit(42, [{"field": "attributes.color"}])
            on_commit.assert_not_called()
            enqueue_temuflow_stock_after_commit(42, changes)
        post.assert_not_called()
        post.return_value.status_code = 202
        on_commit.call_args.args[0]()
        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], "http://orchestrator.test/api/v1/orchestrator/temuflow/42/stock-change")
        self.assertEqual(set(post.call_args.kwargs["json"]), {"event_id"})
        self.assertFalse(post.call_args.kwargs["allow_redirects"])
