"""Celery app. Run a worker with `celery -A mstmakes worker -l info` and the scheduler with
`celery -A mstmakes beat -l info` (see backend/README.md). Without CELERY_BROKER_URL, tasks run
eagerly in the calling process, so tests, CI and a plain runserver need no Redis."""
import logging
import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "mstmakes.settings")

app = Celery("mstmakes")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()  # every installed app's tasks.py


def warn_if_eager_in_production():
    from django.conf import settings

    if settings.CELERY_TASK_ALWAYS_EAGER and not settings.CELERY_ALLOW_EAGER:
        logging.getLogger("apps.core.alerts").error(
            "CELERY_BROKER_URL is not set: tasks run inline in web requests. "
            "Set the broker (Redis) for production, or CELERY_ALLOW_EAGER=1 to accept this."
        )
