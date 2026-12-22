from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework.throttling import ScopedRateThrottle

from accounts.models import User
from events.models import Event

PAYLOAD = {
    "time": "2026-12-01T10:00:00Z",
    "sensor_id": "sensor-1",
    "src_ip": "203.0.113.5",
    "src_port": 51000,
    "username": "root",
    "method": "password",
    "password": "123456",
}


def make_event(**over):
    base = {**PAYLOAD, "time": timezone.now().isoformat(), **over}
    event = Event.from_dict(base)
    event.save()
    return event


@override_settings(SENSOR_API_KEY="test-key")
class IngestTests(APITestCase):
    url = "/api/ingest/"

    def post(self, data, key="test-key", **extra):
        headers = {"HTTP_X_SENSOR_KEY": key} if key is not None else {}
        return self.client.post(self.url, data, format="json", **headers, **extra)

    def test_requires_sensor_key(self):
        self.assertEqual(self.post(PAYLOAD, key=None).status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.post(PAYLOAD, key="wrong").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(Event.objects.count(), 0)

    @override_settings(SENSOR_API_KEY="")
    def test_unset_server_key_denies_everyone(self):
        self.assertEqual(self.post(PAYLOAD, key="").status_code, status.HTTP_403_FORBIDDEN)

    def test_logged_in_user_is_not_a_sensor(self):
        self.client.force_login(User.objects.create_user("u", password="pw-12345-x"))
        self.assertEqual(self.post(PAYLOAD, key=None).status_code, status.HTTP_403_FORBIDDEN)

    def test_accepts_single_event(self):
        r = self.post(PAYLOAD)
        self.assertEqual(r.status_code, status.HTTP_201_CREATED)
        self.assertEqual(r.json(), {"received": 1})
        self.assertEqual(Event.objects.get().username, "root")

    def test_accepts_batch_and_is_idempotent(self):
        batch = [PAYLOAD, {**PAYLOAD, "username": "admin"}]
        self.assertEqual(self.post(batch).status_code, 201)
        self.assertEqual(self.post(batch).status_code, 201)
        self.assertEqual(Event.objects.count(), 2)

    def test_oversized_batch_rejected(self):
        with override_settings(INGEST_MAX_BATCH=2):
            self.assertEqual(self.post([PAYLOAD] * 3).status_code, status.HTTP_400_BAD_REQUEST)

    def test_invalid_payload_is_400_with_details(self):
        r = self.post({**PAYLOAD, "src_ip": "nope", "method": "telepathy"})
        self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("src_ip", r.json())
        self.assertIn("method", r.json())

    def test_stores_hostile_input_exactly(self):
        r = self.post({**PAYLOAD, "username": "ro\u0000ot", "password": "  padded  "})
        self.assertEqual(r.status_code, 201)
        e = Event.objects.get()
        self.assertEqual(e.username, "root")        # NUL removed (PostgreSQL cannot store it)
        self.assertEqual(e.password, "  padded  ")  # whitespace preserved

    def test_throttle_scope_applies(self):
        cache.clear()
        # DRF reads the rates into a class-level dict, so patch that dict.
        with mock.patch.dict(ScopedRateThrottle.THROTTLE_RATES, {"ingest": "2/minute"}):
            codes = [self.post(PAYLOAD).status_code for _ in range(3)]
        self.assertEqual(codes, [201, 201, 429])


class ReadApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("analyst", password="pw-12345-x")

    def setUp(self):
        cache.clear()

    def test_anonymous_cannot_read(self):
        for url in ("/api/events/", "/api/stats/"):
            self.assertIn(self.client.get(url).status_code, (401, 403))

    def test_list_filter_and_search(self):
        make_event(username="root", sensor_id="sensor-1")
        make_event(username="admin", sensor_id="sensor-2", password="admin")
        self.client.force_authenticate(self.user)
        self.assertEqual(len(self.client.get("/api/events/").json()["results"]), 2)
        self.assertEqual(len(self.client.get("/api/events/?sensor_id=sensor-2").json()["results"]), 1)
        self.assertEqual(len(self.client.get("/api/events/?username=root").json()["results"]), 1)
        self.assertEqual(len(self.client.get("/api/events/?search=adm").json()["results"]), 1)
        self.assertEqual(self.client.get("/api/events/?src_ip=garbage").status_code, 400)

    def test_time_window_filter(self):
        make_event(time=(timezone.now() - timedelta(days=3)).isoformat(), username="old")
        make_event(username="new")
        self.client.force_authenticate(self.user)
        cutoff = (timezone.now() - timedelta(days=1)).isoformat()
        r = self.client.get("/api/events/", {"time_after": cutoff})
        self.assertEqual([e["username"] for e in r.json()["results"]], ["new"])

    def test_cursor_pagination_walks_all_rows(self):
        for i in range(5):
            make_event(username=f"u{i}")
        self.client.force_authenticate(self.user)
        seen, url = [], "/api/events/?page_size=2"
        while url:
            data = self.client.get(url).json()
            seen += [e["username"] for e in data["results"]]
            url = data["next"]
        self.assertEqual(len(seen), 5)
        self.assertEqual(len(set(seen)), 5)

    def test_read_output_hides_hash_and_is_read_only(self):
        e = make_event()
        self.client.force_authenticate(self.user)
        data = self.client.get(f"/api/events/{e.pk}/").json()
        self.assertNotIn("event_hash", data)
        self.assertEqual(self.client.delete(f"/api/events/{e.pk}/").status_code, status.HTTP_405_METHOD_NOT_ALLOWED)

    def test_stats(self):
        make_event(username="root", password="123456")
        make_event(username="root", password="123456", src_port=2)
        make_event(username="admin", password="admin", src_ip="198.51.100.7")
        self.client.force_authenticate(self.user)
        data = self.client.get("/api/stats/?hours=24").json()
        self.assertEqual(data["total"], 3)
        self.assertEqual(data["unique_ips"], 2)
        self.assertEqual(data["top_usernames"][0], {"username": "root", "n": 2})
        self.assertEqual(data["top_passwords"][0], {"password": "123456", "n": 2})
        self.assertEqual(sum(h["n"] for h in data["per_hour"]), 3)

    def test_stats_validates_window(self):
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get("/api/stats/?hours=0").status_code, 400)
        self.assertEqual(self.client.get("/api/stats/?hours=99999").status_code, 400)

    def test_token_login(self):
        r = self.client.post("/api/token/", {"username": "analyst", "password": "pw-12345-x"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION="Token " + r.json()["token"])
        self.assertEqual(self.client.get("/api/events/").status_code, 200)

    def test_health_is_public(self):
        r = self.client.get("/api/health/")
        self.assertEqual((r.status_code, r.json()), (200, {"status": "ok"}))
