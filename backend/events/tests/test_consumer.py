import json
from unittest import mock

from django.test import TestCase

from events.consumer import handle_delivery
from events.models import Event

GOOD = {
    "time": "2026-12-01T10:00:00Z", "sensor_id": "sensor-1", "src_ip": "203.0.113.5",
    "src_port": 1, "username": "root", "method": "password", "password": "x",
}


def deliver(body):
    ch, method = mock.Mock(), mock.Mock(delivery_tag=7)
    handle_delivery(ch, method, None, body)
    return ch


class ConsumerCallbackTests(TestCase):
    def test_good_message_is_stored_then_acked(self):
        ch = deliver(json.dumps(GOOD).encode())
        self.assertEqual(Event.objects.count(), 1)
        ch.basic_ack.assert_called_once_with(7)
        ch.basic_nack.assert_not_called()

    def test_redelivery_is_acked_without_a_duplicate(self):
        deliver(json.dumps(GOOD).encode())
        ch = deliver(json.dumps(GOOD).encode())
        self.assertEqual(Event.objects.count(), 1)
        ch.basic_ack.assert_called_once_with(7)

    def test_poison_messages_are_dead_lettered(self):
        for body in (b"not json", b"[1, 2]", b'{"time": "nope"}', b"\xff\xfe"):
            with self.subTest(body=body):
                ch = deliver(body)
                ch.basic_nack.assert_called_once_with(7, requeue=False)
                ch.basic_ack.assert_not_called()
        self.assertEqual(Event.objects.count(), 0)

    def test_temporary_failure_requeues(self):
        with mock.patch("events.consumer.store_message", side_effect=RuntimeError("db down")), \
             mock.patch("events.consumer.time.sleep"):
            ch = deliver(b"{}")
        ch.basic_nack.assert_called_once_with(7, requeue=True)
