# OrcaSlicer CLI, headless, for slicing lithophane quotes (spike, issue #152).
# Build:  docker build -t msm-slicer slicer/
# Slice:  see slicer/README.md
FROM ubuntu:24.04 AS slicer

ARG ORCA_VERSION=2.4.2
ARG ORCA_SHA256=d12fb8c8eac1aecd2dfb6377acd48f994f8fa439ed5292fa532dd82880f029fd
ENV DEBIAN_FRONTEND=noninteractive

# Runtime libraries the AppImage does not bundle (GL, GTK, WebKit), plus
# python3 for the profile flattener.
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl python3 python3-venv time \
        libgl1 libegl1 libglu1-mesa libgtk-3-0t64 libwebkit2gtk-4.1-0 \
        libgstreamer1.0-0 libgstreamer-plugins-base1.0-0 libsecret-1-0 \
        libfontconfig1 libdbus-1-3 libsm6 libice6 libmspack0t64 locales \
    && locale-gen en_US.UTF-8 \
    && rm -rf /var/lib/apt/lists/*
ENV LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8

WORKDIR /opt
RUN curl -fsSL -o orca.AppImage \
        "https://github.com/SoftFever/OrcaSlicer/releases/download/v${ORCA_VERSION}/OrcaSlicer_Linux_AppImage_Ubuntu2404_V${ORCA_VERSION}.AppImage" \
    && echo "${ORCA_SHA256}  orca.AppImage" | sha256sum -c - \
    && chmod +x orca.AppImage \
    && ./orca.AppImage --appimage-extract >/dev/null \
    && mv squashfs-root orca \
    && rm orca.AppImage

COPY profiles/ /opt/profiles/
COPY flatten_profiles.py /opt/flatten_profiles.py

WORKDIR /work
ENTRYPOINT ["/opt/orca/AppRun"]

# Celery worker for the `slicer` queue (store quote and design slices), used by docker-compose.yml:
#   docker build --build-context backend=backend --target worker -t msm-slicer-worker slicer/
# Needs BuildKit (the default builder): it skips this stage for the default target.
FROM slicer AS worker
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY --from=backend requirements.txt .
# packaging: Celery imports it but does not declare it (python:3.13-slim happens to ship it)
RUN python3 -m venv /venv && /venv/bin/pip install -r requirements.txt packaging
# Only the code: never the local db.sqlite3, media/ or bridge.toml.
COPY --from=backend manage.py .
COPY --from=backend mstmakes/ mstmakes/
COPY --from=backend apps/ apps/
ENV PATH=/venv/bin:$PATH SLICER_BIN=/opt/orca/AppRun SLICER_PROFILES_DIR=/opt/profiles MEDIA_ROOT=/data/media
ENTRYPOINT []
CMD ["celery", "-A", "mstmakes", "worker", "-Q", "slicer", "--concurrency", "1", "-l", "info"]

# Default target: the plain slicer CLI, so `docker build -t msm-slicer slicer/` works as before.
FROM slicer AS cli
