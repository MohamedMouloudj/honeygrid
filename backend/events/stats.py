from datetime import timedelta

from django.core.cache import cache
from django.db.models import Count
from django.db.models.functions import TruncHour
from django.utils import timezone

from .models import Event

TOP_N = 10
CACHE_SECONDS = 60


def _top(qs, field: str) -> list[dict]:
    # GROUP BY happens in the database. The second sort key makes ties deterministic.
    return list(qs.values(field).annotate(n=Count("id")).order_by("-n", field)[:TOP_N])


def compute_stats(hours: int) -> dict:
    qs = Event.objects.filter(time__gte=timezone.now() - timedelta(hours=hours))
    return {
        "window_hours": hours,
        "total": qs.count(),
        "unique_ips": qs.values("src_ip").distinct().count(),
        "top_ips": _top(qs, "src_ip"),
        "top_usernames": _top(qs, "username"),
        "top_passwords": _top(qs.filter(method=Event.Method.PASSWORD).exclude(password=""), "password"),
        "sensors": _top(qs, "sensor_id"),
        "methods": _top(qs, "method"),
        "per_hour": list(
            qs.annotate(hour=TruncHour("time")).values("hour").annotate(n=Count("id")).order_by("hour")
        ),
    }


def get_stats(hours: int) -> dict:
    """Cached for a minute: a dashboard refresh should not rerun seven aggregate queries."""
    return cache.get_or_set(f"stats:v1:{hours}", lambda: compute_stats(hours), CACHE_SECONDS)
