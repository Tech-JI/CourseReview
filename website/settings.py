from pathlib import Path

import dj_database_url
from dotenv import load_dotenv

from .config import Config

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# --- Default Configuration ---
DEFAULTS = {
    "DEBUG": True,
    "SECRET_KEY": None,
    "ALLOWED_HOSTS": ["127.0.0.1", "localhost"],
    "CORS_ALLOWED_ORIGINS": ["http://localhost:5173", "http://127.0.0.1:5173"],
    "CSRF_TRUSTED_ORIGINS": [],
    "SESSION": {
        "COOKIE_AGE": 2592000,  # 30 days
        "SAVE_EVERY_REQUEST": True,
        # None derives the value from DEBUG; set explicitly to override.
        "COOKIE_SECURE": None,
    },
    "WEB": {
        "COURSE": {"PAGE_SIZE": 10},
        "REVIEW": {"PAGE_SIZE": 10, "COMMENT_MIN_LENGTH": 30},
    },
    "AUTH": {
        "OTP_TIMEOUT": 120,
        "TEMP_TOKEN_TIMEOUT": 600,
        "TOKEN_RATE_LIMIT": 5,
        "TOKEN_RATE_LIMIT_TIME": 600,
        "PASSWORD_LENGTH_MIN": 10,
        "PASSWORD_LENGTH_MAX": 32,
        "EMAIL_DOMAIN_NAME": "sjtu.edu.cn",
        "ACTION_LIST": ["signup", "login", "reset_password"],
        # Residual jitter tolerance (seconds) applied to the WJ submission
        # timestamp AFTER dynamic clock-offset correction (see
        # apps/auth/utils.estimate_wj_clock_offset). Covers Date-header
        # 1s resolution, RTT asymmetry, and platform processing delay.
        "TIMESTAMP_JITTER_TOLERANCE": 60,
    },
    "DATABASE": {"URL": "sqlite:///db.sqlite3"},
    "REDIS": {"URL": "redis://localhost:6379/0", "MAX_CONNECTIONS": 100},
    "TURNSTILE_SECRET_KEY": None,
    "QUEST": {
        "BASE_URL": "https://wj.sjtu.edu.cn/api/v1/public/export",
        "SIGNUP": {
            "API_KEY": None,
            "URL": None,
            "QUESTIONID": None,
        },
        "LOGIN": {
            "API_KEY": None,
            "URL": None,
            "QUESTIONID": None,
        },
        "RESET_PASSWORD": {
            "API_KEY": None,
            "URL": None,
            "QUESTIONID": None,
        },
    },
    "AUTO_IMPORT_CRAWLED_DATA": True,
    "SJTU_PLUS": {"API_KEY": None},
    "SYLLABUS": {
        "MAX_UPLOAD_SIZE": 20971520,  # 20 MB
        "ALLOWED_EXTENSIONS": [".pdf", ".docx"],
        # AI analysis rejects uploads whose match score is below this.
        "MIN_MATCH_SCORE": 60,
        # Prompt budget in characters; None derives it from LLM.NUM_CTX.
        "MAX_ANALYSIS_CHARS": None,
        # Cap on cached extracted text per uploaded file.
        "MAX_EXTRACTED_CHARS": 400_000,
        # Recycled (orphaned) syllabus files are purged after this many days.
        "RECYCLE_RETENTION_DAYS": 30,
        "RECYCLE_MAX_FILES": 500,
        # Refuse analysis verdicts for text with no sign of the course.
        "REQUIRE_COURSE_SIGNAL": True,
        "REQUIRE_EVIDENCE": True,
    },
    "LLM": {
        "PROVIDER": "ollama",
        "BASE_URL": "http://127.0.0.1:11434",
        "API_KEY": None,
        "MODEL": "qwen3.8:latest",
        "TIMEOUT": 600,
        "NUM_CTX": 32768,
        "MAX_PAGES": 30,
    },
}

config = Config(config_path=BASE_DIR / "config.yaml", defaults=DEFAULTS)


def _bool_or_default(value, default: bool) -> bool:
    """Resolve a tri-state boolean: None keeps the default, strings parse like env."""
    if value is None:
        return default
    if isinstance(value, str):
        return value.lower() in ("true", "1", "yes")
    return bool(value)


# ==============================================================================
#  MANAGED SETTINGS (env > config.yaml > defaults)
# ==============================================================================

# --- Core Security & Behavior ---
SECRET_KEY = config.get("SECRET_KEY")
DEBUG = config.get("DEBUG", cast=bool)
ALLOWED_HOSTS = config.get("ALLOWED_HOSTS", cast=list)
CORS_ALLOWED_ORIGINS = config.get("CORS_ALLOWED_ORIGINS", cast=list)
CSRF_TRUSTED_ORIGINS = config.get("CSRF_TRUSTED_ORIGINS", cast=list)

# Requests arrive via Cloudflare Tunnel over HTTPS; make Django trust the
# forwarded proto so Secure cookies and is_secure() work correctly.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# --- Infrastructure ---
DATABASES = {"default": dj_database_url.parse(config.get("DATABASE.URL"))}
CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": config.get("REDIS.URL"),
        "OPTIONS": {
            "CLIENT_CLASS": "django_redis.client.DefaultClient",
            "CONNECTION_POOL_KWARGS": {
                "max_connections": config.get("REDIS.MAX_CONNECTIONS", cast=int)
            },
        },
        "KEY_PREFIX": "coursereview",
    }
}

# --- Session Management ---
SESSION_COOKIE_AGE = config.get("SESSION.COOKIE_AGE", cast=int)
SESSION_SAVE_EVERY_REQUEST = config.get("SESSION.SAVE_EVERY_REQUEST", cast=bool)
SESSION_COOKIE_SECURE = _bool_or_default(config.get("SESSION.COOKIE_SECURE"), not DEBUG)

# --- Application-Specific Settings ---
AUTH = config.get("AUTH")
WEB = config.get("WEB")
TURNSTILE_SECRET_KEY = config.get("TURNSTILE_SECRET_KEY")
AUTO_IMPORT_CRAWLED_DATA = config.get("AUTO_IMPORT_CRAWLED_DATA", cast=bool)

QUEST = config.get("QUEST")
SYLLABUS = config.get("SYLLABUS")
LLM = config.get("LLM")
SJTU_PLUS = config.get("SJTU_PLUS")
CELERY_BROKER_URL = config.get("REDIS.URL")

# Django admin error emails (empty by default; no mail backend configured)
ADMINS = []


# ==============================================================================
#  DJANGO FRAMEWORK SETTINGS
# ==============================================================================
# These settings define the application's structure and are not meant to be
# configured.

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    # django admin requires django.contrib.staticfiles to be in INSTALLED_APPS
    "django.contrib.staticfiles",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.humanize",
    "debug_toolbar",
    "rest_framework",
    "corsheaders",
    "apps.spider",
    "apps.web",
    "apps.auth",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "debug_toolbar.middleware.DebugToolbarMiddleware",
]

ROOT_URLCONF = "website.urls"
WSGI_APPLICATION = "website.wsgi.application"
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
            ]
        },
    }
]

STATIC_URL = "/static/"
STATIC_ROOT = "/app/staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"  # not served directly; downloads go through the API
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Shanghai"
USE_I18N = True
USE_TZ = True

SESSION_ENGINE = "django.contrib.sessions.backends.cache"
SESSION_CACHE_ALIAS = "default"

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"
    },
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

if DEBUG:
    CORS_ALLOW_ALL_ORIGINS = True
else:
    CORS_ALLOW_ALL_ORIGINS = False
