"""RabbitMQ consumer logic. The management command is a thin wrapper around run_forever().

Delivery model: at-least-once. A message is acknowledged only after it is in the
database, so a crash causes redelivery, and the unique event_hash makes the repeat harmless.
"""
import logging
import time

import pika
from django.conf import settings
from django.db import close_old_connections

from .services import store_message

log = logging.getLogger(__name__)

EXCHANGE = "events"          # sensors publish here (topic exchange)
QUEUE = "ingest"             # this consumer reads here
DEAD_EXCHANGE = "events.dlx"  # rejected messages end up here
DEAD_QUEUE = "ingest.dead"
PREFETCH = 50


def declare_topology(ch) -> None:
    """Create exchanges, queues and bindings. Declaring is idempotent, so the consumer
    can do it on every start. Arguments must match any existing queue exactly."""
    ch.exchange_declare(DEAD_EXCHANGE, exchange_type="fanout", durable=True)
    ch.queue_declare(DEAD_QUEUE, durable=True, arguments={"x-queue-type": "quorum"})
    ch.queue_bind(DEAD_QUEUE, DEAD_EXCHANGE)

    ch.exchange_declare(EXCHANGE, exchange_type="topic", durable=True)
    ch.queue_declare(
        QUEUE,
        durable=True,
        arguments={"x-queue-type": "quorum", "x-dead-letter-exchange": DEAD_EXCHANGE},
    )
    ch.queue_bind(QUEUE, EXCHANGE, routing_key="#")  # every routing key


def handle_delivery(ch, method, properties, body) -> None:
    """Callback for one message. Exactly one of ack or nack is always sent."""
    close_old_connections()  # drop DB connections that timed out while idle
    try:
        store_message(body)
    except ValueError as exc:
        # Poison message: retrying cannot help. requeue=False sends it to the dead-letter queue.
        log.warning("malformed message dead-lettered: %s", exc)
        ch.basic_nack(method.delivery_tag, requeue=False)
        return
    except Exception:
        # Probably temporary (database down). Put it back and slow down a little.
        # Quorum queues dead-letter it after their delivery limit, so it cannot loop forever.
        log.exception("could not store message, requeueing")
        time.sleep(1)
        ch.basic_nack(method.delivery_tag, requeue=True)
        return
    ch.basic_ack(method.delivery_tag)


def run_forever() -> None:
    """Connect, consume, and reconnect with backoff whenever the broker goes away."""
    delay = 1
    while True:
        try:
            connection = pika.BlockingConnection(pika.URLParameters(settings.AMQP_URL))
            try:
                ch = connection.channel()
                declare_topology(ch)
                ch.basic_qos(prefetch_count=PREFETCH)  # at most 50 unacked messages in flight
                ch.basic_consume(queue=QUEUE, on_message_callback=handle_delivery)
                delay = 1
                log.info("consuming from queue %r", QUEUE)
                ch.start_consuming()
            finally:
                if connection.is_open:
                    connection.close()
        except pika.exceptions.AMQPConnectionError as exc:
            log.warning("broker unavailable (%s), retrying in %ss", exc, delay)
            time.sleep(delay)
            delay = min(delay * 2, 30)
