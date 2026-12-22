from django.urls import include, path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("events", views.EventViewSet, basename="event")

urlpatterns = [
    path("health/", views.health, name="health"),
    path("ingest/", views.IngestView.as_view(), name="ingest"),
    path("stats/", views.StatsView.as_view(), name="stats"),
    path("", include(router.urls)),
]
