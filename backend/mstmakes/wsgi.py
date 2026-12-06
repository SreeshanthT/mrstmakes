"""WSGI entry point for gunicorn (backend/Dockerfile): `gunicorn mstmakes.wsgi:application`."""
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "mstmakes.settings")

application = get_wsgi_application()
