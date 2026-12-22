import json

from .models import Event


def store_message(body: bytes | str) -> None:
    """Parse one broker message and store it.

    Raises ValueError when the message can never be stored (not JSON, wrong shape,
    bad IP or time). The consumer sends those to the dead-letter queue instead of
    retrying. Duplicates are silently ignored thanks to the unique event_hash.
    """
    try:
        payload = json.loads(body)
    except (ValueError, RecursionError) as exc:  # JSONDecodeError and UnicodeDecodeError are ValueErrors
        raise ValueError("invalid JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError("payload must be a JSON object")
    Event.objects.bulk_create([Event.from_dict(payload)], ignore_conflicts=True)
