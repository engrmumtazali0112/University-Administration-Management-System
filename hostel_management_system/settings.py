"""
Django settings for hostel_management_system (Vercel + Neon ready).
All secrets come from environment variables - never hard-code them.
"""
import os
from pathlib import Path

import dj_database_url

try:  # local development only; Vercel injects env vars itself
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)
except ImportError:
    pass

BASE_DIR = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------- Core
SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = os.environ.get("DEBUG", "False").lower() == "true"

ALLOWED_HOSTS = [".vercel.app", "localhost", "127.0.0.1"]
CSRF_TRUSTED_ORIGINS = ["https://*.vercel.app"]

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
# Uses Neon Postgres when DATABASE_URL is set, otherwise local SQLite.
DATABASES = {
    "default": dj_database_url.config(
        default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}",
        conn_max_age=0,  # serverless + Neon pooler: don't keep connections open
        ssl_require=bool(os.environ.get("DATABASE_URL")),
    )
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

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

STORAGES = {
    "default": {
        "BACKEND": (
            "cloudinary_storage.storage.MediaCloudinaryStorage"
            if USE_CLOUDINARY
            else "django.core.files.storage.FileSystemStorage"
        ),
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage",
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

# Email verification for self-registered accounts (Student, Warden, University Admin).
# New sign-ups can't sign in until they open the link emailed to them.
EMAIL_VERIFICATION_REQUIRED = _env("EMAIL_VERIFICATION_REQUIRED", default="True").lower() == "true"
# Verification links expire after this many seconds (24 hours).
EMAIL_VERIFICATION_TIMEOUT = int(_env("EMAIL_VERIFICATION_TIMEOUT", default=str(60 * 60 * 24)))
# Minimum seconds between two "resend verification email" requests for one account.
EMAIL_VERIFICATION_RESEND_COOLDOWN = int(_env("EMAIL_VERIFICATION_RESEND_COOLDOWN", default="60"))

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
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
