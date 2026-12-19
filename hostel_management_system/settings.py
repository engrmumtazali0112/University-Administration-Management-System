"""
Django settings for hostel_management_system (Railway + PostgreSQL ready; SQLite locally).
All secrets come from environment variables - never hard-code them.
"""
import os
import sys
from pathlib import Path

import dj_database_url

try:  # local development only; Railway injects env vars itself
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)
except ImportError:
    pass


def _csv(name, default=""):
    """A comma-separated environment variable as a clean list."""
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]

BASE_DIR = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------- Core
DEBUG = os.environ.get("DEBUG", "False").strip().lower() in ("1", "true", "yes", "on")
TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"
# Commands that never touch the database or sessions; the Railway build runs collectstatic,
# so settings must load even before every variable is set correctly.
BUILD_COMMAND = len(sys.argv) > 1 and sys.argv[1] in ("collectstatic", "compress", "check")

import logging as _logging
_settings_log = _logging.getLogger("uniadmin.settings")
# True on Railway (it sets RAILWAY_ENVIRONMENT_NAME / RAILWAY_PROJECT_ID in every service).
ON_RAILWAY = bool(os.environ.get("RAILWAY_ENVIRONMENT_NAME") or os.environ.get("RAILWAY_PROJECT_ID"))

# The fallback lets the build (collectstatic) and a first deploy work before the variable is
# set; `manage.py check --deploy` and the startup log warn until a real key is configured.
SECRET_KEY = (os.environ.get("SECRET_KEY") or "").strip() or "dev-insecure-build-key-change-me"
if SECRET_KEY == "dev-insecure-build-key-change-me" and ON_RAILWAY and not BUILD_COMMAND:
    _settings_log.warning("SECRET_KEY is not set: using an insecure fallback. Set SECRET_KEY in "
                          "Railway > Variables (see docs/DEPLOY_RAILWAY.md).")

# Hosts and CSRF origins: whatever the env lists, plus safe defaults. ".railway.app" also
# matches every *.up.railway.app subdomain; healthcheck.railway.app is the Host header
# Railway's health check sends. Railway's own domain variables are added automatically.
RAILWAY_APP_DOMAIN = "university-administration-management-system-production.up.railway.app"
_railway_domains = [d for d in (os.environ.get("RAILWAY_PUBLIC_DOMAIN"),
                                os.environ.get("RAILWAY_PRIVATE_DOMAIN")) if d]

ALLOWED_HOSTS = list(dict.fromkeys(
    [h.removeprefix("https://").removeprefix("http://").rstrip("/") for h in _csv("ALLOWED_HOSTS")]
    + [RAILWAY_APP_DOMAIN, ".railway.app", ".up.railway.app", "healthcheck.railway.app",
       "localhost", "127.0.0.1", "[::1]"]
    + _railway_domains
))
CSRF_TRUSTED_ORIGINS = list(dict.fromkeys(
    [o.rstrip("/") if "://" in o else f"https://{o.rstrip('/')}" for o in _csv("CSRF_TRUSTED_ORIGINS")]
    + [f"https://{RAILWAY_APP_DOMAIN}", "https://*.railway.app", "https://*.up.railway.app"]
    + [f"https://{d}" for d in _railway_domains[:1] if os.environ.get("RAILWAY_PUBLIC_DOMAIN")]
))

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django_select2",

    "hostel",
]

# Cloudinary media storage (enabled only when CLOUDINARY_URL is set)
USE_CLOUDINARY = bool(os.environ.get("CLOUDINARY_URL"))
if USE_CLOUDINARY:
    INSTALLED_APPS.insert(INSTALLED_APPS.index("django.contrib.staticfiles"), "cloudinary_storage")
    INSTALLED_APPS.append("cloudinary")

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "hostel_management_system.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "hostel.context_processors.user_role",
            ],
        },
    },
]

WSGI_APPLICATION = "hostel_management_system.wsgi.application"

# ---------------------------------------------------------------- Database
# PostgreSQL when DATABASE_URL is set (Railway: reference ${{Postgres.DATABASE_URL}}),
# otherwise the local SQLite file so development needs no database server.
# TLS is required for public hosts; Railway's private network (*.railway.internal) and
# localhost don't use it. Force either way with DATABASE_SSL_REQUIRE=True/False.
def _database_url():
    """DATABASE_URL cleaned of stray spaces/quotes, or '' when unset or unusable.

    An unresolved Railway reference such as ${{Postgres.DATABASE_URL}} (shown literally when
    the referenced service doesn't exist) or a value without a scheme is treated as unusable."""
    raw = (os.environ.get("DATABASE_URL") or "").strip().strip("'\"").strip()
    if not raw:
        return ""
    if "${{" in raw or "://" not in raw or raw.startswith("://"):
        message = ("DATABASE_URL is not a valid connection URL (it looks like an unresolved Railway "
                   "reference or has no scheme). In Railway > Variables set "
                   "DATABASE_URL=${{Postgres.DATABASE_URL}} using the reference picker.")
        if BUILD_COMMAND or TESTING:
            _settings_log.warning(message + " Using SQLite for this command.")
            return ""
        from django.core.exceptions import ImproperlyConfigured
        raise ImproperlyConfigured(message)
    return raw


_DATABASE_URL = _database_url()
if _DATABASE_URL:
    from urllib.parse import urlsplit

    _db_host = (urlsplit(_DATABASE_URL).hostname or "").lower()
    _ssl_default = not (_db_host.endswith(".railway.internal") or _db_host in ("localhost", "127.0.0.1", "::1"))
    DATABASES = {
        "default": dj_database_url.parse(
            _DATABASE_URL,
            conn_max_age=int(os.environ.get("DB_CONN_MAX_AGE", "600")),
            conn_health_checks=True,
            ssl_require=os.environ.get("DATABASE_SSL_REQUIRE", str(_ssl_default)).lower() == "true",
        )
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

# ---------------------------------------------------------------- Auth
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ---------------------------------------------------------------- i18n
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Karachi"
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------- Static & media
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"] if (BASE_DIR / "static").exists() else []

# Uploaded photos. On Railway mount a Volume at /data and set MEDIA_ROOT=/data/media so
# uploads survive redeploys (the container filesystem is wiped on every deploy).
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(os.environ.get("MEDIA_ROOT", str(BASE_DIR / "media")))
# Serve MEDIA_URL from Django itself when DEBUG is off (no separate web server on Railway).
SERVE_MEDIA = os.environ.get("SERVE_MEDIA", "True").lower() == "true"

# Hashed, compressed static files in production. Tests and DEBUG use the plain storage so
# they don't need collectstatic first.
_manifest = not DEBUG and not TESTING and os.environ.get("WHITENOISE_MANIFEST", "True").lower() == "true"
STATICFILES_BACKEND = (
    "whitenoise.storage.CompressedManifestStaticFilesStorage" if _manifest
    else "whitenoise.storage.CompressedStaticFilesStorage"
)
# A template that names a missing static file falls back to the plain URL instead of a 500.
WHITENOISE_MANIFEST_STRICT = False

STORAGES = {
    "default": {
        "BACKEND": (
            "cloudinary_storage.storage.MediaCloudinaryStorage"
            if USE_CLOUDINARY
            else "django.core.files.storage.FileSystemStorage"
        ),
    },
    "staticfiles": {
        "BACKEND": STATICFILES_BACKEND,
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------- Email
# Set these in .env (never commit real credentials). The older SMTP_* names still work.
#   EMAIL_HOST, EMAIL_PORT, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD, EMAIL_USE_TLS,
#   DEFAULT_FROM_EMAIL, PLATFORM_OWNER_EMAIL
# When no SMTP user/password is set, emails are printed to the runserver console
# instead of being sent. Every email is also saved in the NotificationLog table
# (Platform Owner > Audit & email log), so you can test without a mail server.
def _env(name, legacy=None, default=""):
    value = os.environ.get(name)
    if value in (None, "") and legacy:
        value = os.environ.get(legacy)
    return default if value in (None, "") else value


EMAIL_HOST = _env("EMAIL_HOST", "SMTP_HOST", "smtp.gmail.com")
EMAIL_PORT = int(_env("EMAIL_PORT", "SMTP_PORT", "587"))
EMAIL_HOST_USER = _env("EMAIL_HOST_USER", "SMTP_USERNAME")
EMAIL_HOST_PASSWORD = _env("EMAIL_HOST_PASSWORD", "SMTP_PASSWORD")
EMAIL_USE_TLS = _env("EMAIL_USE_TLS", default="True").lower() == "true"
EMAIL_TIMEOUT = int(_env("EMAIL_TIMEOUT", default="10"))
EMAIL_BACKEND = os.environ.get(
    "EMAIL_BACKEND",
    "django.core.mail.backends.smtp.EmailBackend"
    if (EMAIL_HOST_USER and EMAIL_HOST_PASSWORD)
    else "django.core.mail.backends.console.EmailBackend",
)
DEFAULT_FROM_EMAIL = _env("DEFAULT_FROM_EMAIL", "EMAIL_FROM", EMAIL_HOST_USER) or "UniAdmin <no-reply@uniadmin.local>"
EMAIL_TO = os.environ.get("EMAIL_TO", EMAIL_HOST_USER)
# Where Platform Owner alerts go (comma-separated). Active superusers' emails are added automatically.
PLATFORM_OWNER_EMAIL = _env("PLATFORM_OWNER_EMAIL")
# Payments at or above this amount (Rs.) also alert the Platform Owner.
LARGE_PAYMENT_THRESHOLD = int(_env("LARGE_PAYMENT_THRESHOLD", default="50000"))

# ---------------------------------------------------------------- Roles
# Platform Owner is never self-registered. When this is True, Warden and
# University Admin sign-ups are created inactive until the Platform Owner
# activates them (Platform Owner > Users). Recommended for production.
STAFF_SIGNUP_REQUIRES_APPROVAL = _env("STAFF_SIGNUP_REQUIRES_APPROVAL", default="False").lower() == "true"
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard"

# Password reset links expire after this many seconds (1 hour).
PASSWORD_RESET_TIMEOUT = 60 * 60

# ---------------------------------------------------------------- Stripe (if used)
STRIPE_PUBLIC_KEY = os.environ.get("STRIPE_PUBLIC_KEY", "")
STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY", "")
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "")

# Fingerprint scanner. When the local scanner service (hostel/fingerprint_service.py on
# port 5000) is not running, mess applications use a demo fingerprint instead.
# Set FINGERPRINT_MOCK=False in .env once a real DigitalPersona scanner is connected.
FINGERPRINT_MOCK = os.environ.get("FINGERPRINT_MOCK", "True").lower() == "true"


# Branding (used for page titles and the Django admin site)
SITE_NAME = 'University Administration Management System'
SITE_SHORT_NAME = 'UniAdmin'
# ---------------------------------------------------------------- Security (production)
if not DEBUG:
    # Railway terminates HTTPS at its proxy and forwards X-Forwarded-Proto.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # Off by default: Railway already redirects to HTTPS; turn on if you serve plain HTTP too.
    SECURE_SSL_REDIRECT = os.environ.get("SECURE_SSL_REDIRECT", "False").lower() == "true"
    SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", "0"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = SECURE_HSTS_SECONDS > 0
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_REFERRER_POLICY = "same-origin"
    X_FRAME_OPTIONS = "DENY"

# ---------------------------------------------------------------- Logging
# Errors go to stdout so they show in Railway's deploy logs.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": os.environ.get("LOG_LEVEL", "INFO")},
    "loggers": {"django": {"handlers": ["console"], "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO"),
                           "propagate": False}},
}
