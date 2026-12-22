from django.contrib import admin
from django.urls import include, path

from accounts.views import LimitedObtainAuthToken

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("events.urls")),
    path("api/token/", LimitedObtainAuthToken.as_view(), name="api-token"),
]
