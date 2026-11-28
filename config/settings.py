"""
Django settings for the PalletLedger API (warehouse management system).

Everything environment-specific comes from environment variables, so the same
code runs locally (SQLite at $SQLITE_PATH), in the evaluator, and hosted
(PostgreSQL via $DATABASE_URL). See .env.example for the full list.
"""

import os
from pathlib import Path

import dj_database_url

from config.origins import normalize_origins

BASE_DIR = Path(__file__).resolve().parent.parent

# Optional local convenience: read a .env file if present. Real environment variables
# (e.g. the evaluator's) always win because override=False.
try:
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env", override=False)
except ImportError:  # python-dotenv is optional
    pass


def env_list(name: str, default: str = "") -> list[str]:
    """Read a comma-separated env var into a clean list."""
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


# --- Mode ------------------------------------------------------------------
# "Production" = a hosted Postgres database is configured. Local runs and the
# evaluator use SQLite, so they never need production-only secrets.
DATABASE_URL = os.getenv("DATABASE_URL", "")
IS_PRODUCTION = bool(DATABASE_URL)
DEBUG = os.getenv("DJANGO_DEBUG", "0") == "1"

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if IS_PRODUCTION:
        raise RuntimeError("DJANGO_SECRET_KEY must be set when DATABASE_URL is configured.")
    SECRET_KEY = "dev-only-insecure-key-not-for-production"

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost")

# Render sets this to the service's public hostname (e.g. palletledger-api.onrender.com).
# Trusting it automatically removes one manual setting that is easy to get wrong.
RENDER_EXTERNAL_HOSTNAME = os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip()
if RENDER_EXTERNAL_HOSTNAME and RENDER_EXTERNAL_HOSTNAME not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)


# --- Applications ------------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # third party
    "rest_framework",
    "rest_framework.authtoken",
    "corsheaders",
    # local
    "accounts",
    "warehouse",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",  # must run before CommonMiddleware
    "django.middleware.security.SecurityMiddleware",
    # (WhiteNoise is inserted here in production; see "Static files" below.)
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


# --- Database ----------------------------------------------------------------
if IS_PRODUCTION:
    DATABASES = {"default": dj_database_url.parse(DATABASE_URL, conn_max_age=600, conn_health_checks=True)}
else:
    sqlite_path = Path(os.getenv("SQLITE_PATH") or BASE_DIR / "db.sqlite3")
    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": sqlite_path}}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# --- Auth --------------------------------------------------------------------
# Custom user model with a role field. Must exist before the first migration.
AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
    {"NAME": "accounts.validators.MaximumLengthValidator"},
    {"NAME": "accounts.validators.NoWhitespaceValidator"},
]


# --- REST framework ----------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.TokenAuthentication"],
    # Safe default: every endpoint needs a logged-in user unless it opts out.
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    # Per client IP. Configurable because the Playwright suite logs in many times from
    # one machine; a strict limit would cause random 429s during evaluation.
    "DEFAULT_THROTTLE_RATES": {"login": os.getenv("LOGIN_THROTTLE_RATE", "30/min")},
    "EXCEPTION_HANDLER": "config.exceptions.api_exception_handler",
    # JSON only; the HTML browsable API is enabled for local debugging.
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"]
    + (["rest_framework.renderers.BrowsableAPIRenderer"] if DEBUG else []),
}


# --- CORS ----------------------------------------------------------------------
# Normalised: "http://127.0.0.1:5173/" -> "http://127.0.0.1:5173" (+ its localhost twin).
# Without this, a trailing slash in the evaluator's {ui_url} would stop the API from starting.
CORS_ALLOWED_ORIGINS = normalize_origins(env_list("CORS_ALLOWED_ORIGINS", "http://127.0.0.1:5173"))
CSRF_TRUSTED_ORIGINS = normalize_origins(
    env_list("CSRF_TRUSTED_ORIGINS") + ([f"https://{RENDER_EXTERNAL_HOSTNAME}"] if RENDER_EXTERNAL_HOSTNAME else [])
)  # (only the Django admin uses CSRF; the API uses tokens)


# --- Time ----------------------------------------------------------------------
# Stored in UTC; "a day" for the occupancy history is an IST calendar day.
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True


# --- Static files (Django admin) -------------------------------------------------
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# WhiteNoise serves the admin's static files when hosted (after `collectstatic`).
# Locally, runserver serves them itself, so WhiteNoise is left out (no missing-folder warning).
if IS_PRODUCTION:
    MIDDLEWARE.insert(MIDDLEWARE.index("django.middleware.security.SecurityMiddleware") + 1,
                      "whitenoise.middleware.WhiteNoiseMiddleware")

# The manifest storage needs `collectstatic` first, which only the hosted build runs.
# Locally (and in the evaluator) plain storage avoids "missing manifest" errors.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"
        if IS_PRODUCTION
        else "django.contrib.staticfiles.storage.StaticFilesStorage"
    },
}


# --- Production hardening (hosted behind an HTTPS proxy) -------------------------
if IS_PRODUCTION:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = os.getenv("DJANGO_SECURE_SSL_REDIRECT", "1") == "1"
    # The host's health check may call plain HTTP internally; a 301 there could mark us unhealthy.
    SECURE_REDIRECT_EXEMPT = [r"^health/$"]
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 3600
    SECURE_CONTENT_TYPE_NOSNIFF = True


# --- Logging ---------------------------------------------------------------------------
# Hosts show stdout/stderr. Without this, errors (with tracebacks) would be invisible in production.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
    "loggers": {
        "django": {"handlers": ["console"], "level": os.getenv("DJANGO_LOG_LEVEL", "INFO"), "propagate": False},
        # 4xx (403, 409, ...) are normal business answers; only real server errors (5xx) are logged.
        "django.request": {"handlers": ["console"], "level": "ERROR", "propagate": False},
    },
}
