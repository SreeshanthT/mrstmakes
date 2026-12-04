from django.core.management.base import BaseCommand

from apps.honeycomb import parity


class Command(BaseCommand):
    help = "Rewrite the cell parity fixtures from the engine (after a deliberate change to the cell rules)."

    def handle(self, *args, **options):
        self.stdout.write(f"Wrote {parity.write()}")
