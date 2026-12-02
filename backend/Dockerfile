# Ops core image: the Django API (gunicorn), the Celery worker and the Celery beat scheduler.
# Used by docker-compose.yml at the repo root; the slicer worker has its own image (slicer/Dockerfile).
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt gunicorn==23.0.0

# Only the code: never the local db.sqlite3, media/ or bridge.toml (it holds a bridge token).
COPY manage.py .
COPY mstmakes/ mstmakes/
COPY apps/ apps/

ENV MEDIA_ROOT=/data/media STATIC_ROOT=/data/static
EXPOSE 8000
CMD ["gunicorn", "mstmakes.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--timeout", "60", "--access-logfile", "-"]
