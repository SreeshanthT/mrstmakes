from django.core.management.base import BaseCommand

from apps.honeycomb import services


class Command(BaseCommand):
    help = "Delete the files of expired honeycomb quotes that were never ordered (runs nightly)."

    def handle(self, *args, **options):
        result = services.purge_quotes()
        self.stdout.write(f"Purged {result['purged']} quote(s); {result['failed']} failed.")
