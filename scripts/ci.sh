#!/usr/bin/env bash
# CI entry point. GitHub Actions only calls this script, so moving to GitLab or a
# self-hosted runner later means calling the same script from a different file.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"

# Backend: Django checks, migrations check, tests
cd "$root/backend"
python -m pip install --quiet -r requirements.txt -r requirements-honeycomb.txt
python manage.py shell -c "from django.db import connection; connection.ensure_connection(); print('database backend:', connection.vendor)"
python manage.py check
python manage.py makemigrations --check --dry-run
# one process per core (Django clones the test database for each); DJANGO_TEST_PROCESSES=1 runs them one by one
python manage.py test --parallel auto

# Printer bridge (Python package for the shop LAN): tests
cd "$root"
python -m pip install --quiet -e "printer-bridge[dev]"
python -m pytest printer-bridge -q

# Admin panel (React): typecheck, lint, tests, build
cd "$root/admin"
if command -v npm >/dev/null 2>&1; then
  npm ci --no-audit --no-fund
  npm run typecheck
  npm run lint
  npm test
  npm run build
elif [ -n "${CI:-}" ]; then
  echo "npm is required in CI to check the admin panel" >&2
  exit 1
else
  echo "npm not found: skipping the admin panel checks"
fi

# Store (React, the customer-facing lithophane store): typecheck, lint, tests, build
cd "$root/store"
if command -v npm >/dev/null 2>&1; then
  npm ci --no-audit --no-fund
  npm run typecheck
  npm run lint
  npm test
  npm run build
elif [ -n "${CI:-}" ]; then
  echo "npm is required in CI to check the store" >&2
  exit 1
else
  echo "npm not found: skipping the store checks"
fi
