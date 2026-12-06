from django.core.management.base import BaseCommand

from apps.honeycomb import services


class Command(BaseCommand):
    help = "Delete honeycomb units' photos and the files made from them once their time is up (runs nightly)."

    def handle(self, *args, **options):
        result = services.purge_unit_photos()
        self.stdout.write(f"Purged {result['purged']} unit(s); {result['failed']} failed.")
