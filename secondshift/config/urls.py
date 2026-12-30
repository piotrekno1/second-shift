from django.conf import settings
from django.contrib import admin
from django.contrib.auth.decorators import user_passes_test
from django.http import FileResponse, Http404, HttpRequest, JsonResponse
from django.urls import include, path
from django.views.decorators.csrf import csrf_exempt
from health_check.views import HealthCheckView

from secondshift.config.api import api
from secondshift.core.health import HEALTH_CHECKS, STATUS_CHECKS
from secondshift.core.signin import sign_in
from secondshift.core.views import password_reset
from secondshift.mcp_server.api import api as mcp_api
from secondshift.repositories.github.views import (
    github_app_created,
    github_callback,
    github_start,
)
from secondshift.workspaces.views import open_invite


def spa(request: HttpRequest, path: str = "") -> FileResponse:
    index = settings.WEB_DIR / "index.html"
    if not index.exists():
        raise Http404(
            "Dashboard has not been built. Run npm --prefix dashboard run build."
        )
    return FileResponse(index.open("rb"), content_type="text/html")


# Exempt, so a client without a CSRF token gets the 404 too. It changes nothing.
@csrf_exempt
def unknown_api(request: HttpRequest, path: str) -> JsonResponse:
    """Without this, the dashboard page would answer 200 to API clients."""
    return JsonResponse({"detail": "Not found."}, status=404)


superuser_required = user_passes_test(
    lambda user: user.is_superuser, login_url="admin:login"
)

urlpatterns = [
    path("github/connect/", github_start),
    path("github/callback/", github_callback, name="github-callback"),
    path("github/app/created/", github_app_created, name="github-app-created"),
    path("-/admin/", admin.site.urls),
    path("accounts/password/reset/", password_reset),
    path("accounts/", include("allauth.urls")),
    path("sign-in/<str:token>/", sign_in, name="sign-in"),
    path("invite/<str:token>/", open_invite, name="invite"),
    path("api/", api.urls),
    path("api/<path:path>", unknown_api),
    path("mcp", mcp_api.urls),
    path("-/health/", HealthCheckView.as_view(checks=HEALTH_CHECKS)),
    path(
        "-/status/",
        superuser_required(HealthCheckView.as_view(checks=STATUS_CHECKS)),
    ),
    path("", spa),
    path("<path:path>", spa),
]
