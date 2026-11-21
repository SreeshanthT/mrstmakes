#!/usr/bin/env bash
# CI entry point. GitHub Actions only calls this script, so moving to GitLab or a
# self-hosted runner later means calling the same script from a different file.
set -euo pipefail
cd "$(dirname "$0")/../backend"
python -m pip install --quiet -r requirements.txt
python manage.py shell -c "from django.db import connection; connection.ensure_connection(); print('database backend:', connection.vendor)"
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
