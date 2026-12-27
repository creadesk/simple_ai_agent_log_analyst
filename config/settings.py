import os
from pathlib import Path

import dj_database_url
from dotenv import load_dotenv
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
load_dotenv(BASE_DIR / ".env")
DEBUG = os.getenv("DJANGO_DEBUG", "false").lower() in {"1", "true", "yes"}
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "")
if not SECRET_KEY and DEBUG:
    SECRET_KEY = "unsafe-local-development-key-only"
if not SECRET_KEY or SECRET_KEY == "generate-a-unique-secret-before-use":
    raise ImproperlyConfigured("Set an individual DJANGO_SECRET_KEY before starting the application")
ALLOWED_HOSTS = [h.strip() for h in os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver").split(",") if h.strip()]

INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles",
    "rest_framework", "apps.infrastructure.apps.InfrastructureConfig",
    "apps.ingestion.apps.IngestionConfig", "apps.documents.apps.DocumentsConfig",
    "apps.logs.apps.LogsConfig", "apps.analysis.apps.AnalysisConfig", "apps.knowledge.apps.KnowledgeConfig", "apps.operations.apps.OperationsConfig", "apps.webui.apps.WebUIConfig",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware", "whitenoise.middleware.WhiteNoiseMiddleware", "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware", "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware", "django.contrib.messages.middleware.MessageMiddleware",
]
ROOT_URLCONF = "config.urls"
LOGIN_URL = "webui:login"
LOGIN_REDIRECT_URL = "webui:home"
LOGOUT_REDIRECT_URL = "webui:login"
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "DIRS": [], "APP_DIRS": True, "OPTIONS": {"context_processors": ["django.template.context_processors.request", "django.contrib.auth.context_processors.auth", "django.contrib.messages.context_processors.messages"]}}]
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"
DATABASES = {"default": dj_database_url.config(default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}", conn_max_age=60)}
LANGUAGE_CODE = "de-de"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {"staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
API_PAGE_SIZE = int(os.getenv("API_PAGE_SIZE", "50"))
API_MAX_PAGE_SIZE = int(os.getenv("API_MAX_PAGE_SIZE", "200"))
REST_FRAMEWORK = {"DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"], "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"], "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser", "rest_framework.parsers.MultiPartParser", "rest_framework.parsers.FormParser"]}

UPLOAD_MAX_BYTES = int(os.getenv("UPLOAD_MAX_BYTES", str(100 * 1024 * 1024)))
UPLOAD_ALLOWED_EXTENSIONS = {e.strip().lower() for e in os.getenv("UPLOAD_ALLOWED_EXTENSIONS", ".log,.txt,.out,.json,.csv,.md,.pdf").split(",") if e.strip()}
OBJECT_STORAGE_BACKEND = os.getenv("OBJECT_STORAGE_BACKEND", "local").lower()
OBJECT_STORAGE_LOCAL_ROOT = Path(os.getenv("OBJECT_STORAGE_LOCAL_ROOT", str(BASE_DIR / "media")))
if not OBJECT_STORAGE_LOCAL_ROOT.is_absolute():
    OBJECT_STORAGE_LOCAL_ROOT = BASE_DIR / OBJECT_STORAGE_LOCAL_ROOT
OBJECT_STORAGE_S3_BUCKET = os.getenv("OBJECT_STORAGE_S3_BUCKET", "")
OBJECT_STORAGE_S3_ENDPOINT_URL = os.getenv("OBJECT_STORAGE_S3_ENDPOINT_URL") or None
OBJECT_STORAGE_S3_REGION = os.getenv("OBJECT_STORAGE_S3_REGION", "us-east-1")
OBJECT_STORAGE_S3_ACCESS_KEY = os.getenv("OBJECT_STORAGE_S3_ACCESS_KEY", "")
OBJECT_STORAGE_S3_SECRET_KEY = os.getenv("OBJECT_STORAGE_S3_SECRET_KEY", "")
CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0")
CELERY_WORKER_LOGFILE = os.getenv("CELERY_WORKER_LOGFILE", "").strip() or str(LOG_DIR / "celery.log")
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_TIME_LIMIT = 5400
CELERY_TASK_SOFT_TIME_LIMIT = 5100
CELERY_WORKER_MAX_TASKS_PER_CHILD = 100
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_TASK_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_RESULT_BACKEND = None
from celery.schedules import crontab
CELERY_BEAT_SCHEDULE = {
    "dispatch-pending-work-every-minute": {"task": "operations.dispatch_pending", "schedule": 60.0},
    "recover-stale-work-every-five-minutes": {"task": "operations.recover_stale", "schedule": 300.0},
    "apply-retention-daily": {"task": "operations.apply_retention", "schedule": crontab(hour=2, minute=15)},
}
INGESTION_STALE_AFTER_MINUTES = int(os.getenv("INGESTION_STALE_AFTER_MINUTES", "100"))
ANALYSIS_STALE_AFTER_MINUTES = int(os.getenv("ANALYSIS_STALE_AFTER_MINUTES", "35"))

# Retention is configurable per data class; values are defaults, not policy limits.
RETENTION_DAYS = {
    "raw_files": int(os.getenv("RETENTION_RAW_FILES_DAYS", "90")),
    "extracted_content": int(os.getenv("RETENTION_EXTRACTED_CONTENT_DAYS", "30")),
    "analysis_results": int(os.getenv("RETENTION_ANALYSIS_RESULTS_DAYS", "365")),
    "audit_events": int(os.getenv("RETENTION_AUDIT_EVENTS_DAYS", "365")),
}
AI_EXTERNAL_ENABLED = os.getenv("AI_EXTERNAL_ENABLED", "false").lower() in {"1", "true", "yes"}
AI_MASK_SENSITIVE_DATA = os.getenv("AI_MASK_SENSITIVE_DATA", "true").lower() in {"1", "true", "yes"}
AI_LOCAL_MODEL_ENABLED = os.getenv("AI_LOCAL_MODEL_ENABLED", "false").lower() in {"1", "true", "yes"}
AI_LOG_FULL_EXCHANGES = os.getenv("AI_LOG_FULL_EXCHANGES", "false").lower() in {"1", "true", "yes"}
AI_INPUT_MODE = os.getenv("AI_INPUT_MODE", "incident_focused").lower()
AI_CONTEXT_MAX_CHARS = int(os.getenv("AI_CONTEXT_MAX_CHARS", "16000"))
AI_REASONING_EFFORT = os.getenv("AI_REASONING_EFFORT", "low").strip().lower()
AI_PROVIDER = os.getenv("AI_PROVIDER", "rules").lower()
AI_MODEL_NAME = os.getenv("AI_MODEL_NAME", "")
AI_OPENAI_BASE_URL = os.getenv("AI_OPENAI_BASE_URL", "https://api.openai.com/v1")
AI_OPENAI_API_KEY = os.getenv("AI_OPENAI_API_KEY", "")
AI_REQUEST_TIMEOUT_SECONDS = int(os.getenv("AI_REQUEST_TIMEOUT_SECONDS", "45"))
AI_MASK_EXTRA_REGEXES = os.getenv("AI_MASK_EXTRA_REGEXES", "[]")
AI_EMBEDDING_PROVIDER = os.getenv("AI_EMBEDDING_PROVIDER", "hashing").lower()
AI_EMBEDDING_MODEL = os.getenv("AI_EMBEDDING_MODEL", "")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": os.getenv("LOG_LEVEL", "INFO")},
    "loggers": {"django.request": {"handlers": ["console"], "level": "WARNING", "propagate": False}},
}
