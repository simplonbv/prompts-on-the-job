"""Prompts on the Job deployment settings, including optional OIDC."""

import os

from kik_os.project.settings import *

ROOT_URLCONF = "potj.urls"
OIDC_REQUIRED = os.environ.get("KIK_REQUIRE_OIDC", "").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
OIDC_HTTP_TIMEOUT = 10
KIK_OS_SECRET_KEY = os.environ.get("KIK_OS_SECRET_KEY", "")
if OIDC_REQUIRED and not KIK_OS_SECRET_KEY and not os.environ.get("KIK_OS_SECRET_BOX"):
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured("Set KIK_OS_SECRET_KEY to encrypt OIDC credentials.")

if OIDC_REQUIRED:
    from kik_os.project.settings import _env

    INSTALLED_APPS.append("kik_oidc")
    KIK_EXTRA_OPEN_PATHS = ("/oidc",)
    KIK_CENTRAL_PATHS = ("/oidc/", "/logout/")
    issuer = _env("OIDC_ISSUER")
    OIDC_RP_SCOPES = _env("OIDC_SCOPES", "openid email profile urn:zitadel:iam:org:id:401871944598684146")
    AUTHLIB_OAUTH_CLIENTS = {
        "oidc": {
            "client_id": _env("OIDC_CLIENT_ID"),
            "client_secret": _env("OIDC_CLIENT_SECRET"),
            "server_metadata_url": issuer.removesuffix("/")
            + "/.well-known/openid-configuration",
            "client_kwargs": {
                "scope": OIDC_RP_SCOPES,
                "default_timeout": OIDC_HTTP_TIMEOUT,
                **(
                    {"code_challenge_method": "S256"}
                    if os.environ.get("OIDC_PKCE", "").lower()
                    in ("1", "true", "yes", "on")
                    else {}
                ),
            },
        },
    }
    LOGIN_URL = "/oidc/login"
    AUTHENTICATION_BACKENDS = [
        "kik_oidc.auth.SsoAuthenticationBackend",
        "django.contrib.auth.backends.ModelBackend",
    ]
    MIDDLEWARE.insert(
        MIDDLEWARE.index("django.contrib.auth.middleware.AuthenticationMiddleware") + 1,
        "kik_oidc.middleware.OidcSessionMiddleware",
    )
