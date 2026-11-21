"""Celery app. Run a worker with `celery -A mstmakes worker -l info` and the scheduler with
`celery -A mstmakes beat -l info` (see backend/README.md). Without CELERY_BROKER_URL, tasks run
eagerly in the calling process, so tests, CI and a plain runserver need no Redis."""
import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "mstmakes.settings")

app = Celery("mstmakes")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()  # every installed app's tasks.py
