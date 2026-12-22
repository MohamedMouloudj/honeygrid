from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase

from events.models import Event

BASE = {
    "time": "2026-12-01T10:00:00.123456789Z",  # Go's RFC3339Nano: nine fractional digits
    "sensor_id": "sensor-1",
    "src_ip": "203.0.113.5",
    "src_port": 51000,
    "username": "root",
    "method": "password",
    "password": "123456",
}


class FromDictTests(SimpleTestCase):
    def test_parses_sensor_timestamp_and_fields(self):
        e = Event.from_dict(BASE)
        self.assertEqual(e.src_ip, "203.0.113.5")
        self.assertEqual(e.time.year, 2026)
        self.assertEqual(e.time.utcoffset().total_seconds(), 0)

    def test_hash_is_stable_and_sensitive_to_content(self):
        self.assertEqual(Event.from_dict(BASE).event_hash, Event.from_dict(dict(BASE)).event_hash)
        self.assertNotEqual(Event.from_dict(BASE).event_hash, Event.from_dict({**BASE, "password": "x"}).event_hash)

    def test_separator_in_username_cannot_collide(self):
        a = Event.from_dict({**BASE, "username": "a|b", "password": "c"})
        b = Event.from_dict({**BASE, "username": "a", "password": "b|c"})
        self.assertNotEqual(a.event_hash, b.event_hash)

    def test_hostile_text_is_cleaned(self):
        e = Event.from_dict({**BASE, "username": "ro\x00ot", "password": "p" * 1000, "client_version": "\ud800x"})
        self.assertEqual(e.username, "root")
        self.assertEqual(len(e.password), 256)
        self.assertNotIn("\ud800", e.client_version)

    def test_ipv6_is_normalised(self):
        e = Event.from_dict({**BASE, "src_ip": "2001:0db8:0000:0000:0000:0000:0000:0001"})
        self.assertEqual(e.src_ip, "2001:db8::1")

    def test_bad_port_becomes_none(self):
        self.assertIsNone(Event.from_dict({**BASE, "src_port": 99999}).src_port)
        self.assertIsNone(Event.from_dict({**BASE, "src_port": "abc"}).src_port)

    def test_rejects_unusable_input(self):
        for bad in ({}, {**BASE, "time": "yesterday"}, {**BASE, "src_ip": "not-an-ip"}, {**BASE, "time": 5}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                Event.from_dict(bad)


class DedupeTests(TestCase):
    def test_unique_hash_blocks_duplicates(self):
        Event.from_dict(BASE).save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Event.from_dict(BASE).save()

    def test_bulk_create_ignore_conflicts_is_a_noop_for_duplicates(self):
        Event.objects.bulk_create([Event.from_dict(BASE)], ignore_conflicts=True)
        Event.objects.bulk_create([Event.from_dict(BASE)], ignore_conflicts=True)
        self.assertEqual(Event.objects.count(), 1)
