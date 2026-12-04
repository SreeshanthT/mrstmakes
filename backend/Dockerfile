# Ops core images, used by docker-compose.yml at the repo root; the slicer worker has its own image (slicer/Dockerfile).
#   docker build backend/                          -> the API (gunicorn), the Celery worker and beat (last stage)
#   docker build --target honeycomb backend/       -> the honeycomb worker (photo cut-out and STL build)
# Needs BuildKit (the default builder): it skips the honeycomb stage for the default target.

# --- Honeycomb worker: the `honeycomb` queue (apps/honeycomb, docs/honeycomb.md). About 1 GB of RAM. ---
FROM python:3.13-slim AS honeycomb

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    U2NET_HOME=/opt/u2net

# libgomp1: onnxruntime's OpenMP runtime, missing from the slim image
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt requirements-honeycomb.txt ./
RUN pip install -r requirements.txt -r requirements-honeycomb.txt
# The person cut-out model, baked in: the worker never downloads it at run time.
RUN python -c "from rembg import new_session; new_session('u2net_human_seg')" \
    && ls -l "$U2NET_HOME"

# Only the code: never the local db.sqlite3, media/ or bridge.toml (it holds a bridge token).
COPY manage.py .
COPY mstmakes/ mstmakes/
COPY apps/ apps/

ENV MEDIA_ROOT=/data/media
CMD ["celery", "-A", "mstmakes", "worker", "-Q", "honeycomb", "--concurrency", "1", "-l", "info"]

# --- API, Celery worker and beat (the default target) ---
FROM python:3.13-slim AS api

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
