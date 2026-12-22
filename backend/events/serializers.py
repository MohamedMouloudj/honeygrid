from django.core.validators import ProhibitNullCharactersValidator
from rest_framework import serializers

from .models import Event


class EventSerializer(serializers.ModelSerializer):
    """Read representation of a stored event (the dedupe hash stays internal)."""

    class Meta:
        model = Event
        fields = [
            "id", "time", "sensor_id", "src_ip", "src_port", "username", "method",
            "password", "key_type", "key_fingerprint", "client_version", "created_at",
        ]
        read_only_fields = fields


class RawTextField(serializers.CharField):
    """CharField for honeypot input.

    DRF strips whitespace by default (a password of " x " would change) and rejects
    NUL characters (an attacker could then make a whole batch fail). Both defaults
    are wrong here: we want to store exactly what was sent.
    """

    def __init__(self, **kwargs):
        kwargs.setdefault("allow_blank", True)
        kwargs.setdefault("trim_whitespace", False)
        super().__init__(**kwargs)
        self.validators = [v for v in self.validators if not isinstance(v, ProhibitNullCharactersValidator)]


class EventIngestSerializer(serializers.Serializer):
    """One captured attempt, as the sensor sends it. Same names as the Go struct."""

    time = serializers.DateTimeField(help_text="RFC 3339 timestamp, for example 2026-12-01T10:00:00Z.")
    sensor_id = RawTextField(allow_blank=False)
    src_ip = serializers.IPAddressField()
    src_port = serializers.IntegerField(min_value=0, max_value=65535, required=False, allow_null=True)
    username = RawTextField(required=False)
    method = serializers.ChoiceField(choices=Event.Method.choices)
    password = RawTextField(required=False)
    key_type = RawTextField(required=False)
    key_fingerprint = RawTextField(required=False)
    client_version = RawTextField(required=False)


class IngestResultSerializer(serializers.Serializer):
    received = serializers.IntegerField(help_text="Events accepted. Duplicates count as received but are stored once.")


# ------------------------------------------------------------------- stats
class IPCountSerializer(serializers.Serializer):
    src_ip = serializers.CharField()
    n = serializers.IntegerField()


class UsernameCountSerializer(serializers.Serializer):
    username = serializers.CharField(allow_blank=True)
    n = serializers.IntegerField()


class PasswordCountSerializer(serializers.Serializer):
    password = serializers.CharField()
    n = serializers.IntegerField()


class SensorCountSerializer(serializers.Serializer):
    sensor_id = serializers.CharField()
    n = serializers.IntegerField()


class MethodCountSerializer(serializers.Serializer):
    method = serializers.CharField()
    n = serializers.IntegerField()


class HourCountSerializer(serializers.Serializer):
    hour = serializers.DateTimeField()
    n = serializers.IntegerField()


class StatsQuerySerializer(serializers.Serializer):
    hours = serializers.IntegerField(
        min_value=1, max_value=720, default=72, help_text="Size of the time window, in hours (1 to 720)."
    )


class StatsSerializer(serializers.Serializer):
    window_hours = serializers.IntegerField()
    total = serializers.IntegerField()
    unique_ips = serializers.IntegerField()
    top_ips = IPCountSerializer(many=True)
    top_usernames = UsernameCountSerializer(many=True)
    top_passwords = PasswordCountSerializer(many=True)
    sensors = SensorCountSerializer(many=True)
    methods = MethodCountSerializer(many=True)
    per_hour = HourCountSerializer(many=True)
