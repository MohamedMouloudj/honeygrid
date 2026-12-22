import django_filters
from django import forms

from .models import Event


class IPAddressFilter(django_filters.Filter):
    """Exact match on an IP address, validated first.

    django-filter would treat the column as plain text. SQLite shrugs, but PostgreSQL
    raises an error (HTTP 500) when asked to compare an inet column with "garbage".
    Validating makes a bad value a clean HTTP 400 instead.
    """

    field_class = forms.GenericIPAddressField


class EventFilter(django_filters.FilterSet):
    """Query string filters for GET /api/events/.

    Example: /api/events/?sensor_id=sensor-1&username=root&time_after=2026-12-01T00:00:00Z
    """

    src_ip = IPAddressFilter()
    time_after = django_filters.IsoDateTimeFilter(field_name="time", lookup_expr="gte")
    time_before = django_filters.IsoDateTimeFilter(field_name="time", lookup_expr="lte")

    class Meta:
        model = Event
        fields = ["sensor_id", "src_ip", "username", "method"]
