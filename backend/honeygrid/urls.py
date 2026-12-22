from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView

from accounts.views import LimitedObtainAuthToken
from events.web import dashboard

urlpatterns = [
    path("", dashboard, name="dashboard"),
    path("admin/", admin.site.urls),
    # login, logout, password change... (templates/registration/login.html is ours)
    path("accounts/", include("django.contrib.auth.urls")),
    # REST API
    path("api/", include("events.urls")),
    path("api/token/", LimitedObtainAuthToken.as_view(), name="api-token"),
    # OpenAPI 3 schema and the two UIs that render it
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("api/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
]
