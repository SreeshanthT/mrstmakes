from django.core.management.base import BaseCommand

from apps.fulfilment.services import purge_lithophane_photos


class Command(BaseCommand):
    help = "Delete customer lithophane photos whose retention time is up (also runs nightly in Celery beat)."

    def handle(self, *args, **options):
        result = purge_lithophane_photos()
        self.stdout.write(f"purged: {result['purged']}, failed: {result['failed']}")
