"""
ClaimBridge project settings.

This file configures the whole Django project: which apps are installed,
which database is used, where templates and static files live, and how
security features (sessions, CSRF, password hashing) behave.

IMPORTANT: no secret is written in this file. Every sensitive value
(database password, SECRET_KEY, SMTP password, encryption keys) is read
from environment variables. In development those variables come from a
`.env` file in the project root (see `.env.example`), which is loaded by
python-dotenv below and must never be committed to version control.
"""

import os
import warnings
from pathlib import Path

from dotenv import load_dotenv

# BASE_DIR is the folder that contains manage.py. Every other path is built from it.
BASE_DIR = Path(__file__).resolve().parent.parent

# Read KEY=value pairs from .env into os.environ (does nothing if the file is missing).
load_dotenv(BASE_DIR / ".env")


def env(name, default=None):
    """Return an environment variable, or `default` when it is not set."""
    return os.environ.get(name, default)


def env_bool(name, default=False):
    """Read 'true/1/yes' style environment variables as a Python boolean."""
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


# ---------------------------------------------------------------------------
# Core security settings
# ---------------------------------------------------------------------------
DEBUG = env_bool("DJANGO_DEBUG", False)

SECRET_KEY = env("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if DEBUG:
        # Development convenience only. Production must always set DJANGO_SECRET_KEY.
        SECRET_KEY = "dev-only-insecure-secret-key-change-me"
    else:
        raise RuntimeError("DJANGO_SECRET_KEY must be set when DJANGO_DEBUG is false.")

ALLOWED_HOSTS = [h.strip() for h in env("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = [o.strip() for o in env("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]

# On Vercel, the platform sets VERCEL=1 and the deployment's own host names
# (VERCEL_URL, VERCEL_BRANCH_URL, VERCEL_PROJECT_PRODUCTION_URL). They are allowed
# automatically so preview deployments work without editing the settings.
ON_VERCEL = bool(os.environ.get("VERCEL"))
for _name in ("VERCEL_URL", "VERCEL_BRANCH_URL", "VERCEL_PROJECT_PRODUCTION_URL"):
    _host = os.environ.get(_name, "").strip()
    if _host and _host not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_host)
        CSRF_TRUSTED_ORIGINS.append(f"https://{_host}")

# The public base URL is printed inside QR codes and SMS links, e.g. https://claimbridge.pk
SITE_URL = env("SITE_URL", "http://127.0.0.1:8000").rstrip("/")

# ---------------------------------------------------------------------------
# Applications
# ---------------------------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    # ClaimBridge apps (each one owns one business area, see ARCHITECTURE.md)
    "core",          # shared helpers: landing page, template tags, rate limiting, crypto
    "accounts",      # users, organizations (manufacturer/retailer), partnerships
    "catalog",       # product models, categories, retailer stock and stock history
    "sales",         # customers and point-of-sale registrations (12-digit unit IDs)
    "warranties",    # warranty records, claims and printable documents
    "deliveries",    # delivery contacts, private delivery links and the OTP service
    "integrations",  # retailer-owned SMS (Veevo Tech) and SMTP settings, message log
    "portal",        # public QR lookup and the verified customer warranty portal
    "dashboard",     # manufacturer and retailer overview pages and reports
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # Serves the CSS, JavaScript, fonts and images when DEBUG is off (production).
    # Django itself only serves static files in development.
    "whitenoise.middleware.WhiteNoiseMiddleware",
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
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.claimbridge",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# ---------------------------------------------------------------------------
# Database: PostgreSQL only (credentials come from the environment)
# ---------------------------------------------------------------------------
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("POSTGRES_DB", "claimbridge"),
        "USER": env("POSTGRES_USER", "claimbridge"),
        "PASSWORD": env("POSTGRES_PASSWORD", ""),
        "HOST": env("POSTGRES_HOST", "localhost"),
        "PORT": env("POSTGRES_PORT", "5432"),
        # Seconds a connection is kept open for the next request (0 = close after each request).
        "CONN_MAX_AGE": int(env("POSTGRES_CONN_MAX_AGE", "60")),
        # "require" for hosted PostgreSQL such as Supabase; "prefer" works for a local server.
        "OPTIONS": {"sslmode": env("POSTGRES_SSLMODE", "prefer")},
    }
}
# Supabase "Transaction pooler" (port 6543) is the best fit for serverless hosts such as
# Vercel. It hands each transaction to any free server connection, so Django must not
# use server-side cursors or prepared statements there.
if env("POSTGRES_POOLER", "").lower() == "transaction":
    DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"] = True
    DATABASES["default"]["OPTIONS"]["prepare_threshold"] = None

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------
# We use our own User model (accounts.User) that logs in with an email address.
AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "dashboard:home"
LOGOUT_REDIRECT_URL = "core:landing"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Django hashes passwords with PBKDF2-SHA256 by default (many iterations + salt).
# Plain-text passwords are never stored.

# ---------------------------------------------------------------------------
# Sessions and cookies
# ---------------------------------------------------------------------------
SESSION_COOKIE_AGE = 60 * 60 * 8          # business users are logged out after 8 hours
SESSION_COOKIE_HTTPONLY = True             # JavaScript cannot read the session cookie
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = env_bool("DJANGO_SECURE_COOKIES", not DEBUG)
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
if not DEBUG:
    SECURE_SSL_REDIRECT = env_bool("DJANGO_SSL_REDIRECT", True)
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Cache is used for rate limiting (login throttling, OTP/IP limits).
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "claimbridge_cache",
    }
}

# ---------------------------------------------------------------------------
# Internationalisation
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Karachi"   # Pakistani businesses; stored in UTC, displayed in PKT
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------------
# Static and uploaded files
# ---------------------------------------------------------------------------
STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"   # filled by `python manage.py collectstatic` on the server
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    # Compressed (gzip/brotli) copies of static files, served by WhiteNoise.
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}
if ON_VERCEL:
    # Vercel runs collectstatic during the build and serves the files from its CDN.
    # It supports this storage (versioned file names, so browsers can cache forever).
    STORAGES["staticfiles"]["BACKEND"] = "whitenoise.storage.CompressedManifestStaticFilesStorage"

# Uploaded files (logos, product photos, claim attachments).
#   MEDIA_STORAGE=local  -> the media/ folder (development, a VPS with a disk)
#   MEDIA_STORAGE=s3     -> an S3-compatible bucket such as Supabase Storage. Required on
#                           Vercel, whose file system is read-only and temporary.
# The bucket stays PRIVATE: files are still served by ClaimBridge (core.views.public_media
# and the claim attachment view), so claim photos keep their permission check.
MEDIA_STORAGE = env("MEDIA_STORAGE", "local").lower()
if MEDIA_STORAGE == "s3":
    STORAGES["default"] = {
        "BACKEND": "core.storage.PrivateMediaStorage",
        "OPTIONS": {
            "bucket_name": env("S3_BUCKET", "claimbridge-media"),
            "endpoint_url": env("S3_ENDPOINT_URL"),           # https://<project-ref>.storage.supabase.co/storage/v1/s3
            "region_name": env("S3_REGION"),                  # e.g. eu-west-1 (shown on the same Supabase page)
            "access_key": env("S3_ACCESS_KEY_ID"),
            "secret_key": env("S3_SECRET_ACCESS_KEY"),
            "addressing_style": "path",
            "signature_version": "s3v4",
            "default_acl": None,
            "file_overwrite": False,                          # never replace another upload with the same name
            "querystring_auth": False,
        },
    }
# Development (and tests) read files straight from static/, so collectstatic is only
# needed on the real server. Without collectstatic, WhiteNoise would warn that
# staticfiles/ does not exist; that warning is expected here and silenced.
WHITENOISE_USE_FINDERS = True
warnings.filterwarnings("ignore", message="No directory at", category=UserWarning)

MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

# Upload limits (checked again in core.validators for each file field).
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024

# ---------------------------------------------------------------------------
# Platform email (verification and password reset emails sent by ClaimBridge itself)
# Retailers configure their OWN SMTP server separately in the Integrations page.
# ---------------------------------------------------------------------------
EMAIL_BACKEND = env("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = env("EMAIL_HOST", "")
EMAIL_PORT = int(env("EMAIL_PORT", "587"))
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "ClaimBridge <no-reply@claimbridge.local>")

# ---------------------------------------------------------------------------
# ClaimBridge specific settings
# ---------------------------------------------------------------------------
# Key used to encrypt retailer API keys and SMTP passwords (Fernet, 32 url-safe base64 bytes).
# Generate one with:  python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
FIELD_ENCRYPTION_KEY = env("FIELD_ENCRYPTION_KEY", "")

# Key used to create keyed HMAC digests of CNIC numbers and OTP codes.
HMAC_SECRET_KEY = env("HMAC_SECRET_KEY", "")
if DEBUG and not HMAC_SECRET_KEY:
    HMAC_SECRET_KEY = "dev-only-hmac-key"
if not HMAC_SECRET_KEY:
    raise RuntimeError("HMAC_SECRET_KEY must be set when DJANGO_DEBUG is false.")

# "simulate" stores SMS/email in the local Developer Outbox instead of sending them.
# "live" sends real SMS through Veevo Tech and real email through the retailer's SMTP server.
MESSAGING_MODE = env("MESSAGING_MODE", "simulate").lower()
VEEVO_SMS_URL = env("VEEVO_SMS_URL", "https://api.veevotech.com/v3/sendsms")

# SMTP hosts/ports retailers are allowed to use (restricts server-side requests).
ALLOWED_SMTP_PORTS = [465, 587]

# OTP rules from PRD section 06.
OTP_LENGTH = 6
OTP_EXPIRY_SECONDS = 5 * 60
OTP_MAX_ATTEMPTS_PER_CODE = 5
OTP_RESEND_COOLDOWN_SECONDS = 60
OTP_WINDOW_SECONDS = 30 * 60
OTP_MAX_SENDS_PER_WINDOW = 5
OTP_MAX_FAILURES_PER_WINDOW = 15

DELIVERY_LINK_HOURS = 24            # delivery links expire after 24 hours
PORTAL_SESSION_MINUTES = 30         # verified customer access lasts 30 minutes

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"simple": {"format": "[{levelname}] {name}: {message}", "style": "{"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "simple"}},
    "loggers": {
        "claimbridge": {"handlers": ["console"], "level": "INFO"},
    },
}
