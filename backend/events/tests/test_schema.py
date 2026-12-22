import yaml
from django.test import TestCase

from accounts.models import User


class OpenApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("analyst", password="pw-12345-x")

    def test_docs_need_login(self):
        for url in ("/api/schema/", "/api/docs/", "/api/redoc/"):
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_schema_describes_every_endpoint(self):
        self.client.force_login(self.user)
        r = self.client.get("/api/schema/")
        self.assertEqual(r.status_code, 200)
        spec = yaml.safe_load(r.content)
        self.assertTrue(spec["openapi"].startswith("3."))
        paths = set(spec["paths"])
        for expected in ("/api/events/", "/api/events/{id}/", "/api/ingest/", "/api/stats/", "/api/health/", "/api/token/"):
            self.assertIn(expected, paths)
        ingest_params = [p["name"] for p in spec["paths"]["/api/ingest/"]["post"]["parameters"]]
        self.assertIn("X-Sensor-Key", ingest_params)

    def test_swagger_and_redoc_render(self):
        self.client.force_login(self.user)
        self.assertContains(self.client.get("/api/docs/"), "swagger-ui")
        self.assertEqual(self.client.get("/api/redoc/").status_code, 200)
