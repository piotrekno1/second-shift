# ruff: noqa: F403, F405
from secondshift.config.constants import (
    AppEnv,
    ArtifactStorage,
    Environment,
    Service,
)
from secondshift.config.settings.base import *

if ENVIRONMENT != Environment.PRODUCTION:
    raise ImproperlyConfigured(
        "secondshift.config.settings.production requires SECONDSHIFT_ENV=production"
    )


def is_public_origin(url: str) -> bool:
    """An https://host or https://host:port address, with nothing else in it."""
    try:
        origin = urlsplit(url)
        port = origin.port
    except ValueError:
        return False
    return (
        origin.scheme == "https"
        and bool(origin.hostname)
        and not (origin.username or origin.password or origin.query or origin.fragment)
        and origin.path in {"", "/"}
        and port != 0
    )


links_people = SERVICE in {Service.WEB, Service.WORKER}
process_cache = CACHES["default"]["BACKEND"] in {
    "django.core.cache.backends.locmem.LocMemCache",
    "django.core.cache.backends.dummy.DummyCache",
}
bucket = ARTIFACT_STORAGES[ArtifactStorage.S3]["OPTIONS"]["bucket_name"]
github_app = (
    GITHUB_APP_ID,
    GITHUB_APP_SLUG,
    GITHUB_APP_CLIENT_ID,
    GITHUB_APP_CLIENT_SECRET,
    GITHUB_APP_PRIVATE_KEY,
)
# What a server needs, and what to fix when it's missing. The process refuses
# to start, and lists every problem at once.
problems = [
    (not SECRET_KEY, f"{AppEnv.SECRET_KEY} must be set"),
    (not FIELD_ENCRYPTION_KEY, f"{AppEnv.ENCRYPTION_KEY} must be set"),
    # base.py falls back to SQLite, which a server never uses.
    (
        not env.str(AppEnv.DATABASE_URL, default=""),
        f"{AppEnv.DATABASE_URL} must be set",
    ),
    (DEBUG, f"{AppEnv.DEBUG} must be off"),
    (process_cache, f"{AppEnv.CACHE_URL} must be shared by every process"),
    (
        SERVICE == Service.WEB and not CSRF_TRUSTED_ORIGINS,
        f"{AppEnv.CSRF_TRUSTED_ORIGINS} must be set",
    ),
    (
        links_people and not is_public_origin(FRONTEND_URL),
        f"{AppEnv.PUBLIC_URL} must be the public HTTPS address",
    ),
    (
        ARTIFACT_STORAGE == ArtifactStorage.S3 and not bucket,
        "SECONDSHIFT_ARTIFACT_BUCKET must be set for s3 storage",
    ),
    (
        SERVICE == Service.WORKER and not RUNNER_SERVICE_URL,
        f"{AppEnv.RUNNER_SERVICE_URL} must be set",
    ),
    (
        SERVICE == Service.WORKER and len(RUNNER_SERVICE_TOKEN) < 32,
        f"{AppEnv.RUNNER_SERVICE_TOKEN} must contain at least 32 characters",
    ),
    (
        SERVICE == Service.WORKER and not MODEL_GATEWAY_URL,
        f"{AppEnv.MODEL_GATEWAY_URL} must be set",
    ),
    # A partial App would silently turn off repository sync.
    (
        links_people and any(github_app) and not all(github_app),
        "All SECONDSHIFT_GITHUB_APP_* settings must be set together",
    ),
]
if found := [message for problem, message in problems if problem]:
    raise ImproperlyConfigured(
        "Production settings are incomplete:\n- " + "\n- ".join(found)
    )

# --- HTTPS hardening ---------------------------------------------------------

# Trust X-Forwarded-Proto only from a TLS-terminating proxy that overwrites it
# (kamal-proxy does). The app container must not be reachable any other way.
if env.bool("SECONDSHIFT_BEHIND_TLS_PROXY", default=True):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# The gateway process is reached only by trusted orchestration services.
SECURE_SSL_REDIRECT = SERVICE != Service.GATEWAY
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
