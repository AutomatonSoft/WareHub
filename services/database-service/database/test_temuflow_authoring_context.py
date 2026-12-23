"""Real database regression for private draft KID scope, no external transport."""
import os
from unittest.mock import patch

from django.test import TestCase, override_settings
from rest_framework.test import APIRequestFactory

from .models import Ean, Kid
from .temuflow_views import TemuflowAuthoringContextAPIView


@override_settings(ORCHESTRATOR_SERVICE_AUTH_TOKEN="qa-only-context",
    ORCHESTRATOR_SERVICE_ALLOWED_HOSTS=["testserver"], ALLOWED_HOSTS=["testserver"])
class AuthoringContextTests(TestCase):
    def test_stage_jv_and_archive_semantics(self):
        normal = Kid.objects.create(account="JV", place="1A")
        negative = Kid.objects.create(account="JV", place="-2B")
        archived = Kid.objects.create(account="JV", place="3", archived=True)
        foreign = Kid.objects.create(account="XL", place="4")
        Ean.objects.bulk_create([Ean(kid=normal, main_ean_jv="4062292005305")])
        request = APIRequestFactory().get("/", HTTP_X_WAREHUB_SERVICE_TOKEN="qa-only-context")
        view = TemuflowAuthoringContextAPIView.as_view()
        with patch.dict(os.environ, {"APP_ENV": "stage"}):
            response = view(request, pk=normal.pk)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data, {"kid_id": normal.pk, "account": "JV", "source_ean": "4062292005305"})
            for kid in (negative, archived, foreign):
                self.assertEqual(view(request, pk=kid.pk).status_code, 404)
            self.assertEqual(view(APIRequestFactory().get("/"), pk=normal.pk).status_code, 403)
        with patch.dict(os.environ, {"APP_ENV": "prod"}):
            self.assertEqual(view(request, pk=normal.pk).status_code, 404)
