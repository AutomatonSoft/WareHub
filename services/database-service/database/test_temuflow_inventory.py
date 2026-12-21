from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIRequestFactory

from .temuflow_views import TemuflowInventoryAPIView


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
    def test_gross_quantity_is_not_mistaken_for_available_stock(self, get_kid, attributes, ean):
        get_kid.return_value = SimpleNamespace(pk=42, place="3", archived=False, in_transit=False, stock_status="in_stock")
        attributes.objects.filter.return_value.values.return_value.first.return_value = {"quantity": 50}
        ean.objects.filter.return_value.values.return_value.first.return_value = {"temu": None, "jv": "4069943933444"}
        request = self.request_factory.get("/", HTTP_X_WAREHUB_SERVICE_TOKEN="mock-inventory")

        response = self.view(request, pk=42)
        self.assertEqual(response.data, {"kid_id": 42, "eans": ["4069943933444"], "recorded_quantity": 50, "available_quantity": None})

        get_kid.return_value.in_transit = True
        response = self.view(request, pk=42)
        self.assertEqual(response.data["available_quantity"], 0)
