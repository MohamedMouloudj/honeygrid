import hashlib
import ipaddress
import json
from datetime import timezone as dt_timezone

from django.db import models
from django.db.models import Q
from django.utils.dateparse import parse_datetime

# Max stored length of each text field. Longer input is truncated, not rejected:
# a honeypot should keep what attackers send rather than bounce it.
TEXT_LIMITS = {
    "sensor_id": 64,
    "username": 128,
    "method": 16,
    "password": 256,
    "key_type": 32,
    "key_fingerprint": 128,
    "client_version": 128,
}
# Fields that identify an event. Their hash is the dedupe key.
HASHED_TEXT = ("sensor_id", "username", "method", "password", "key_fingerprint")


def clean_text(value, max_len: int) -> str:
    """Make hostile input safe to store.

    Attackers control these strings, so: coerce to str, drop NUL bytes (PostgreSQL
    refuses them), replace lone surrogates (they cannot be encoded as UTF-8) and truncate.
    """
    if value is None:
        return ""
    text = str(value).replace("\x00", "")
    text = text.encode("utf-8", "replace").decode("utf-8")
    return text[:max_len]


def _clean_port(value):
    if isinstance(value, bool):
        return None
    try:
        port = int(value)
    except (TypeError, ValueError):
        return None
    return port if 0 <= port <= 65535 else None


class Event(models.Model):
    """One login attempt captured by a sensor. Mirrors the Go sensor's JSON."""

    class Method(models.TextChoices):
        PASSWORD = "password"
        PUBLICKEY = "publickey"

    time = models.DateTimeField(
        db_index=True, help_text="When the sensor saw the attempt (UTC)."
    )
    sensor_id = models.CharField(max_length=TEXT_LIMITS["sensor_id"])
    src_ip = models.GenericIPAddressField(db_index=True)
    src_port = models.PositiveIntegerField(null=True, blank=True)
    username = models.CharField(
        max_length=TEXT_LIMITS["username"], blank=True, db_index=True
    )
    method = models.CharField(max_length=TEXT_LIMITS["method"], choices=Method.choices)
    password = models.CharField(max_length=TEXT_LIMITS["password"], blank=True)
    key_type = models.CharField(max_length=TEXT_LIMITS["key_type"], blank=True)
    key_fingerprint = models.CharField(
        max_length=TEXT_LIMITS["key_fingerprint"], blank=True
    )
    client_version = models.CharField(
        max_length=TEXT_LIMITS["client_version"], blank=True
    )
    event_hash = models.CharField(max_length=64, unique=True, editable=False)
    created_at = models.DateTimeField(
        auto_now_add=True, help_text="When the backend stored it."
    )

    class Meta:
        ordering = ["-time"]
        indexes = [
            models.Index(fields=["sensor_id", "-time"], name="event_sensor_time_idx")
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(src_port__isnull=True) | Q(src_port__lte=65535),
                name="event_src_port_valid",
            ),
        ]

    def __str__(self):
        return f"{self.src_ip} {self.username!r} @ {self.time:%Y-%m-%d %H:%M}"

    # ------------------------------------------------------------ factories
    @classmethod
    def build(cls, time, raw: dict) -> "Event":
        """Build an unsaved Event from already-parsed values. The one place that
        cleans input and computes the dedupe hash, so API, importer and consumer
        always agree. Raises ValueError for an unusable source IP."""
        when = (
            time.astimezone(dt_timezone.utc)
            if time.tzinfo
            else time.replace(tzinfo=dt_timezone.utc)
        )
        ip = str(ipaddress.ip_address(clean_text(raw.get("src_ip"), 64).split("%")[0]))
        port = _clean_port(raw.get("src_port"))
        text = {
            name: clean_text(raw.get(name), limit)
            for name, limit in TEXT_LIMITS.items()
        }
        # JSON, not "a|b|c": a username containing "|" must not be able to collide.
        material = json.dumps(
            [when.isoformat(), ip, port, *(text[f] for f in HASHED_TEXT)],
            separators=(",", ":"),
        )
        digest = hashlib.sha256(material.encode()).hexdigest()
        return cls(time=when, src_ip=ip, src_port=port, event_hash=digest, **text)

    @classmethod
    def from_dict(cls, payload: dict) -> "Event":
        """Build an unsaved Event from one raw sensor JSON object.
        Raises ValueError for anything malformed."""
        try:
            raw_time = payload["time"]
            when = parse_datetime(raw_time) if isinstance(raw_time, str) else None
            if when is None:
                raise ValueError("invalid time")
            return cls.build(when, payload)
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError(f"malformed event: {exc!r}") from exc
