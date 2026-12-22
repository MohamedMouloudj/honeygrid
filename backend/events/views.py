from django.db import connection
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view, inline_serializer
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.parsers import JSONParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from django.conf import settings

from .filters import EventFilter
from .models import Event
from .pagination import EventCursorPagination
from .permissions import IsSensor
from .serializers import (
    EventIngestSerializer,
    EventSerializer,
    IngestResultSerializer,
    StatsQuerySerializer,
    StatsSerializer,
)
from .stats import get_stats


@extend_schema(
    tags=["system"],
    auth=[],
    summary="Liveness and database check",
    responses={
        200: inline_serializer("Health", {"status": serializers.CharField()}),
        503: inline_serializer("Unhealthy", {"status": serializers.CharField()}),
    },
)
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def health(request):
    """Used by Docker healthchecks and load balancers. No login, no data."""
    try:
        connection.ensure_connection()
    except Exception:  # any DB failure means "not ready"
        return Response({"status": "database unavailable"}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
    return Response({"status": "ok"})


class IngestView(APIView):
    """Receive events from sensors over HTTP (the RabbitMQ consumer is the other way in)."""

    # No session or token auth: sensors are machines identified by X-Sensor-Key only.
    # Dropping SessionAuthentication also means CSRF does not apply to this endpoint.
    authentication_classes = []
    permission_classes = [IsSensor]
    parser_classes = [JSONParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "ingest"

    @extend_schema(
        tags=["ingest"],
        summary="Submit captured login attempts",
        description=(
            "Accepts one event object, or a JSON array of up to 1000 of them. "
            "The call is idempotent: sending the same event again stores it only once."
        ),
        parameters=[
            OpenApiParameter("X-Sensor-Key", OpenApiTypes.STR, OpenApiParameter.HEADER, required=True,
                             description="Shared secret configured on the sensor."),
        ],
        request=EventIngestSerializer,
        responses={201: IngestResultSerializer},
        auth=[],
    )
    def post(self, request):
        many = isinstance(request.data, list)
        if many and len(request.data) > settings.INGEST_MAX_BATCH:
            return Response(
                {"detail": f"At most {settings.INGEST_MAX_BATCH} events per request."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        serializer = EventIngestSerializer(data=request.data, many=many)
        serializer.is_valid(raise_exception=True)
        items = serializer.validated_data if many else [serializer.validated_data]
        events = [Event.build(item["time"], item) for item in items]
        # One INSERT for the batch. ignore_conflicts turns duplicates into no-ops.
        Event.objects.bulk_create(events, ignore_conflicts=True)
        return Response({"received": len(events)}, status=status.HTTP_201_CREATED)


@extend_schema_view(
    list=extend_schema(tags=["events"], summary="List events, newest first (cursor pagination)"),
    retrieve=extend_schema(tags=["events"], summary="Get one event"),
)
class EventViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only access to stored events. Needs a session or token."""

    queryset = Event.objects.all()
    serializer_class = EventSerializer
    pagination_class = EventCursorPagination
    filterset_class = EventFilter
    search_fields = ["username", "client_version", "key_fingerprint"]


class StatsView(APIView):
    """Aggregate numbers for the dashboard."""

    @extend_schema(
        tags=["stats"],
        summary="Top attackers, usernames, passwords and a per-hour timeline",
        parameters=[StatsQuerySerializer],
        responses=StatsSerializer,
    )
    def get(self, request):
        query = StatsQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        return Response(StatsSerializer(get_stats(query.validated_data["hours"])).data)
