import os
from pathlib import Path

from celery.schedules import crontab

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-change-me")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "*").split(",")

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.admin",
    "django.contrib.staticfiles",  # Django admin CSS/JS: runserver serves it, collectstatic for nginx
    "rest_framework",
    "rest_framework.authtoken",
    "corsheaders",
    "apps.core",
    "apps.catalog",
    "apps.production",
    "apps.inventory",
    "apps.sales",
    "apps.fulfilment",
    "apps.store",
    "apps.honeycomb",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",  # first, so even refusals carry the CORS headers
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
]

ROOT_URLCONF = "mstmakes.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]

# PostgreSQL when POSTGRES_DB is set, SQLite for quick local runs and tests.
if os.environ.get("POSTGRES_DB"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ["POSTGRES_DB"],
            "USER": os.environ.get("POSTGRES_USER", "postgres"),
            "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
            "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
            "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        }
    }
else:
    DATABASES = {
        "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Kolkata"  # shown in IST; stored in UTC
USE_TZ = True

STATIC_URL = "static/"
# `collectstatic` target (Django admin CSS/JS); nginx serves it in docker-compose.yml.
STATIC_ROOT = os.environ.get("STATIC_ROOT", str(BASE_DIR / "staticfiles"))

# File storage (apps/core/storage.py): S3 when AWS_STORAGE_BUCKET is set, else MEDIA_ROOT.
MEDIA_ROOT = os.environ.get("MEDIA_ROOT", str(BASE_DIR / "media"))
MEDIA_URL = os.environ.get("MEDIA_URL", "/media/")
AWS_STORAGE_BUCKET = os.environ.get("AWS_STORAGE_BUCKET", "")
AWS_REGION = os.environ.get("AWS_REGION", "ap-south-1")
AWS_ACCESS_KEY_ID = os.environ.get("AWS_ACCESS_KEY_ID", "")
AWS_SECRET_ACCESS_KEY = os.environ.get("AWS_SECRET_ACCESS_KEY", "")
AWS_S3_ENDPOINT_URL = os.environ.get("AWS_S3_ENDPOINT_URL", "")  # optional, for S3-compatible stores
STORAGE_LINK_SECONDS = int(os.environ.get("STORAGE_LINK_SECONDS", "600"))  # upload/download link lifetime

# Slicer for store quotes (production/slicer.py; slicer/README.md). OrcaSlicer or Bambu Studio CLI.
SLICER_BIN = os.environ.get("SLICER_BIN", "")
SLICER_TIMEOUT_SECONDS = int(os.environ.get("SLICER_TIMEOUT_SECONDS", "600"))
# a honeycomb quote never ordered keeps its photo and every file made from it this long (docs/05)
HONEYCOMB_QUOTE_KEEP_HOURS = int(os.environ.get("HONEYCOMB_QUOTE_KEEP_HOURS", "48"))
# the slicer's own BBL system presets, which an imported Bambu Studio preset `inherits` from (slicer image)
SLICER_SYSTEM_PRESETS_DIR = os.environ.get("SLICER_SYSTEM_PRESETS_DIR", "/opt/orca/resources/profiles/BBL")

# Background jobs (mstmakes/celery.py). Without a broker, tasks run eagerly in the caller.
CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL", "")  # e.g. redis://localhost:6379/0
CELERY_TASK_ALWAYS_EAGER = not CELERY_BROKER_URL
# Running tasks inline in production breaks "answer webhooks fast"; mstmakes/celery.py warns unless allowed.
CELERY_ALLOW_EAGER = os.environ.get("CELERY_ALLOW_EAGER", "1" if DEBUG else "0") == "1"
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_TASK_IGNORE_RESULT = True  # no result backend; jobs record their outcome in our tables
CELERY_TIMEZONE = TIME_ZONE
# Slicing needs the slicer binary and up to 3 GB of RAM, so it runs on its own worker:
# `celery -A mstmakes worker -Q slicer --concurrency 1` in the slicer image (backend/README.md).
CELERY_TASK_ROUTES = {"apps.store.tasks.slice_quote": {"queue": "slicer"},
                      "apps.store.tasks.slice_design": {"queue": "slicer"},
                      "apps.production.tasks.import_slicer_preset": {"queue": "slicer"},
                      # cutting the person out needs rembg and its model (about 1 GB of RAM): its own worker,
                      # `celery -A mstmakes worker -Q honeycomb --concurrency 1` (docs/honeycomb.md)
                      "apps.honeycomb.tasks.prepare_photo": {"queue": "honeycomb"},
                      "apps.honeycomb.tasks.prepare_design": {"queue": "honeycomb"},
                      "apps.honeycomb.tasks.build_quote": {"queue": "honeycomb"},
                      "apps.honeycomb.tasks.build_unit": {"queue": "honeycomb"},
                      "apps.honeycomb.tasks.build_stand": {"queue": "honeycomb"},
                      "apps.honeycomb.tasks.slice_quote_parts": {"queue": "slicer"}}
CELERY_BEAT_SCHEDULE = {
    # times are IST (CELERY_TIMEZONE); later issues add their nightly jobs here
    "check-stock-ledger": {
        "task": "apps.inventory.tasks.check_stock_ledger",
        "schedule": crontab(hour=1, minute=30),
    },
    "retry-failed-sync-events": {
        "task": "apps.core.tasks.retry_failed_sync_events",
        "schedule": crontab(hour=2, minute=0),
    },
    "purge-idempotency-keys": {
        "task": "apps.core.tasks.purge_idempotency_keys",
        "schedule": crontab(hour=3, minute=30),
    },
    "purge-lithophane-photos": {
        "task": "apps.fulfilment.tasks.purge_lithophane_photos",
        "schedule": crontab(hour=4, minute=0),
    },
    "purge-store-quotes": {
        "task": "apps.store.tasks.purge_store_quotes",
        "schedule": crontab(hour=4, minute=15),
    },
    "purge-honeycomb-quotes": {
        "task": "apps.honeycomb.tasks.purge_honeycomb_quotes",
        "schedule": crontab(hour=4, minute=20),
    },
    "purge-honeycomb-photos": {
        "task": "apps.honeycomb.tasks.purge_honeycomb_photos",
        "schedule": crontab(hour=4, minute=25),
    },
    # cancels website orders unpaid after 24 h; their photos go RELEASE_GRACE_DAYS later (store/services.py)
    "cancel-unpaid-store-orders": {
        "task": "apps.store.tasks.cancel_unpaid_store_orders",
        "schedule": crontab(hour=4, minute=0),
    },
}

# Shipping aggregator (apps/fulfilment/carriers): "fake" until a real client is chosen.
SHIPPING_CARRIER = os.environ.get("SHIPPING_CARRIER", "fake")
SHIPPING_WEBHOOK_SECRET = os.environ.get("SHIPPING_WEBHOOK_SECRET", "")
SHIPPING_FAKE_FAIL = os.environ.get("SHIPPING_FAKE_FAIL", "0") == "1"
# The fake carrier hands out fake AWBs and labels; refuse it in production unless asked for explicitly.
SHIPPING_ALLOW_FAKE = os.environ.get("SHIPPING_ALLOW_FAKE", "1" if DEBUG else "0") == "1"

# Payment gateway (apps/sales/payments): "fake" for development, "razorpay" in production. Only gateway ids
# are stored, never card or UPI details.
PAYMENT_GATEWAY = os.environ.get("PAYMENT_GATEWAY", "fake")
RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID", "")
RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "")
RAZORPAY_WEBHOOK_SECRET = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")
PAYMENT_FAKE_FAIL = os.environ.get("PAYMENT_FAKE_FAIL", "0") == "1"
# The fake gateway takes no money; refuse it in production unless asked for explicitly.
PAYMENT_ALLOW_FAKE = os.environ.get("PAYMENT_ALLOW_FAKE", "1" if DEBUG else "0") == "1"

# Email (order confirmations). The console backend prints mails in development; production sends by SMTP.
EMAIL_BACKEND = os.environ.get(
    "EMAIL_BACKEND",
    "django.core.mail.backends.console.EmailBackend" if DEBUG else "django.core.mail.backends.smtp.EmailBackend")
EMAIL_HOST = os.environ.get("EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "1") == "1"
EMAIL_TIMEOUT = int(os.environ.get("EMAIL_TIMEOUT", "10"))
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "Mr. ST Makes <orders@localhost>")
# The store frontend's address: links in customer emails point there (no trailing slash). No default in
# production: without it no confirmation is sent (the Owner is alerted) rather than one with a localhost link.
STORE_PUBLIC_URL = os.environ.get("STORE_PUBLIC_URL", "http://localhost:5174" if DEBUG else "").rstrip("/")

# Encrypts printer LAN access codes (catalog/secrets.py); derived from SECRET_KEY when empty.
PRINTER_CODE_KEY = os.environ.get("PRINTER_CODE_KEY", "")
# A printer counts as online when the bridge reported it within this many seconds.
PRINTER_ONLINE_SECONDS = int(os.environ.get("PRINTER_ONLINE_SECONDS", "60"))

# Checked when a password is set from the panel (POST /users/, set-password) or by createsuperuser.
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.TokenAuthentication"],
    # Deny by default: every view must declare perms_by_action (Django permissions per action).
    "DEFAULT_PERMISSION_CLASSES": ["apps.core.permissions.RolePermission"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_FILTER_BACKENDS": [
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
    "EXCEPTION_HANDLER": "apps.core.exceptions.api_exception_handler",
    # Who the client is: REMOTE_ADDR, unless that many trusted proxies (nginx, a load balancer) sit in front
    # and append to X-Forwarded-For. Never None: DRF would then trust the whole client-supplied header.
    "NUM_PROXIES": int(os.environ.get("TRUSTED_PROXY_COUNT", "0")),
    # Public store API (apps/store): per-IP limits per scope; staff endpoints are not throttled.
    "DEFAULT_THROTTLE_RATES": {
        "store_read": os.environ.get("STORE_THROTTLE_READ", "120/min"),
        "store_estimate": os.environ.get("STORE_THROTTLE_ESTIMATE", "60/min"),
        "store_quote": os.environ.get("STORE_THROTTLE_QUOTE", "20/hour"),
        "store_quote_submit": os.environ.get("STORE_THROTTLE_QUOTE_SUBMIT", "60/hour"),
        "store_order": os.environ.get("STORE_THROTTLE_ORDER", "20/hour"),
        # customer accounts (#337): sign-in codes are emailed, so they are the tightest
        "store_account": os.environ.get("STORE_THROTTLE_ACCOUNT", "120/min"),
        "store_account_code": os.environ.get("STORE_THROTTLE_ACCOUNT_CODE", "10/hour"),
        "store_account_login": os.environ.get("STORE_THROTTLE_ACCOUNT_LOGIN", "30/hour"),
    },
}

# Throttle counters (and any other cache) are shared between web workers only through Redis: set
# CACHE_REDIS_URL in production, or each process counts on its own and restarts reset the limits.
CACHE_REDIS_URL = os.environ.get("CACHE_REDIS_URL", "")
CACHES = {"default": ({"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": CACHE_REDIS_URL}
                      if CACHE_REDIS_URL else {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"})}

# Public store API: the store frontend's origins may call /api/v1/store/ from the browser (nothing else).
CORS_ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("STORE_ALLOWED_ORIGINS", "").split(",") if o.strip()]
CORS_URLS_REGEX = r"^/api/v1/store/.*$"
# the account cookie (#337) goes with the store's requests; the store and the API share a site (SameSite=Lax)
CORS_ALLOW_CREDENTIALS = True
# Cloudflare Turnstile on quote and order creation. The fake token "test-pass" works only when allowed
# and no real secret is set, so a production server with a secret never takes it.
TURNSTILE_SECRET = os.environ.get("TURNSTILE_SECRET", "")
TURNSTILE_ALLOW_FAKE = os.environ.get("TURNSTILE_ALLOW_FAKE", "1" if DEBUG else "0") == "1"
TURNSTILE_TIMEOUT_SECONDS = 5

# Logs go to the console (the worker's and the web server's output). ERROR on apps.core.alerts is an Owner alert.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "{asctime} {levelname} {name}: {message}", "style": "{"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "loggers": {
        "apps": {"handlers": ["console"], "level": os.environ.get("APP_LOG_LEVEL", "INFO"), "propagate": False},
        "celery": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}
