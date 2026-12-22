from django.contrib import admin

from .models import Event


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    """Read-only browser for events. Captured evidence should not be edited by hand."""

    list_display = ("time", "sensor_id", "src_ip", "username", "method")
    list_filter = ("sensor_id", "method")
    search_fields = ("username", "client_version")
    date_hierarchy = "time"
    readonly_fields = [f.name for f in Event._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
