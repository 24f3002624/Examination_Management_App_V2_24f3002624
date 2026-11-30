import os


BASE_DIR = os.path.abspath(os.path.dirname(__file__))


class Config:
    """Central configuration for the Examination Management Portal V2."""

    SECRET_KEY = os.environ.get(
        "SECRET_KEY", "emp-v2-development-jwt-secret-key-min-32-bytes"
    )
    JWT_SECRET_KEY = os.environ.get("JWT_SECRET_KEY", SECRET_KEY)
    JWT_ALGORITHM = "HS256"
    JWT_EXPIRY_HOURS = int(os.environ.get("JWT_EXPIRY_HOURS", "12"))

    DATABASE_PATH = os.environ.get(
        "DATABASE_PATH", os.path.join(BASE_DIR, "examination.db")
    )

    REDIS_URL = os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0")
    CACHE_DEFAULT_TTL = int(os.environ.get("CACHE_DEFAULT_TTL", "180"))
    CACHE_ENABLED = os.environ.get("CACHE_ENABLED", "1") == "1"

    CELERY_BROKER_URL = os.environ.get(
        "CELERY_BROKER_URL", "redis://127.0.0.1:6379/0"
    )
    CELERY_RESULT_BACKEND = os.environ.get(
        "CELERY_RESULT_BACKEND", "redis://127.0.0.1:6379/1"
    )
    CELERY_TIMEZONE = os.environ.get("CELERY_TIMEZONE", "Asia/Kolkata")
    DAILY_REMINDER_HOUR = int(os.environ.get("DAILY_REMINDER_HOUR", "8"))
    DAILY_REMINDER_MINUTE = int(os.environ.get("DAILY_REMINDER_MINUTE", "0"))

    # Notification channels (Email / SMTP / MailHog & Google Chat Webhook)
    SMTP_HOST = os.environ.get("SMTP_HOST", "127.0.0.1")
    SMTP_PORT = int(os.environ.get("SMTP_PORT", "1025"))
    SMTP_USERNAME = os.environ.get("SMTP_USERNAME", "")
    SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
    SMTP_USE_TLS = os.environ.get("SMTP_USE_TLS", "0") == "1"
    SMTP_FROM_EMAIL = os.environ.get(
        "SMTP_FROM_EMAIL", "noreply@emp-portal.local"
    )
    SMTP_ENABLED = os.environ.get("SMTP_ENABLED", "1") == "1"
    GOOGLE_CHAT_WEBHOOK_URL = os.environ.get("GOOGLE_CHAT_WEBHOOK_URL", "")

    ADMIN_NAME = os.environ.get("ADMIN_NAME", "Administrator")
    ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@example.com")
    ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "Admin@123")

    EXPORTS_DIR = os.environ.get(
        "EXPORTS_DIR", os.path.join(BASE_DIR, "exports")
    )
    REPORTS_DIR = os.environ.get(
        "REPORTS_DIR", os.path.join(BASE_DIR, "reports")
    )
