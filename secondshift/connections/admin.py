from django.contrib import admin
from django.http import HttpRequest

from secondshift.connections.models import Connection, GitHubApp


@admin.register(Connection)
class ConnectionAdmin(admin.ModelAdmin):
    list_display = (
        "provider",
        "display_name",
        "binding_key",
        "kind",
        "workspace",
        "status",
        "expires_at",
    )
    list_filter = ("provider", "kind", "status", "auth_strategy")
    search_fields = (
        "display_name",
        "binding_key",
        "workspace__name",
        "external_account_id",
    )
    exclude = ("access_token", "refresh_token", "delivery_url")
    readonly_fields = ("created_at", "updated_at")


@admin.register(GitHubApp)
class GitHubAppAdmin(admin.ModelAdmin):
    """Delete the App here to create another one in the dashboard."""

    fields = ("slug", "app_id", "client_id", "created_at")
    list_display = ("slug", "app_id", "created_at")

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(
        self, request: HttpRequest, obj: GitHubApp | None = None
    ) -> bool:
        return False
