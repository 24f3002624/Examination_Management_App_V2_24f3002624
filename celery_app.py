import os

from celery import Celery
from celery.schedules import crontab

from config import Config


def _enable_redis_resp2_compat():
    # Windows Redis 3.x only supports RESP2; disable RESP3 maintenance handshakes in redis-py
    try:
        import redis.connection
        import redis.maint_notifications

        if getattr(redis.connection, "DEFAULT_RESP_VERSION", 2) > 2:
            redis.connection.DEFAULT_RESP_VERSION = 2

        maint_cls = getattr(redis.maint_notifications, "MaintNotificationsConfig", None)
        if maint_cls is not None and not getattr(maint_cls, "_emp_resp2_patched", False):
            original_init = maint_cls.__init__

            def _resp2_safe_init(self, enabled="auto", *args, **kwargs):
                if enabled == "auto":
                    enabled = False
                original_init(self, enabled=enabled, *args, **kwargs)

            maint_cls.__init__ = _resp2_safe_init
            maint_cls._emp_resp2_patched = True
    except Exception:
        pass


_enable_redis_resp2_compat()


def make_celery():
    broker_url = os.environ.get("CELERY_BROKER_URL", Config.CELERY_BROKER_URL)
    result_backend = os.environ.get("CELERY_RESULT_BACKEND", Config.CELERY_RESULT_BACKEND)
    eager_mode = os.environ.get("CELERY_TASK_ALWAYS_EAGER", "0") == "1"

    celery_app = Celery("emp_v2", broker=broker_url, backend=result_backend, include=["tasks"])
    celery_app.conf.update(
        timezone=Config.CELERY_TIMEZONE,
        enable_utc=False,
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        task_track_started=True,
        broker_connection_retry_on_startup=True,
        task_always_eager=eager_mode,
        task_store_eager_result=eager_mode,
        beat_schedule={
            "daily-examination-reminders": {
                "task": "tasks.send_daily_exam_reminders",
                "schedule": crontab(hour=Config.DAILY_REMINDER_HOUR, minute=Config.DAILY_REMINDER_MINUTE),
                "args": (7,),
            },
            "monthly-admin-examination-report": {
                "task": "tasks.send_monthly_admin_report",
                "schedule": crontab(day_of_month=1, hour=9, minute=0),
            },
        },
    )
    return celery_app


celery = make_celery()
