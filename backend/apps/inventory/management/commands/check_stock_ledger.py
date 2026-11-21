import sys

from django.core.management.base import BaseCommand

from apps.inventory.services import run_ledger_check


class Command(BaseCommand):
    help = "Rebuild every stock lot from its movements; list mismatches and exit 1 if there are any."

    def handle(self, *args, **options):
        mismatches = run_ledger_check()
        for m in mismatches:
            self.stdout.write(f"lot {m['lot_id']}: cached {m['cached']} ledger {m['ledger']}")
        if mismatches:
            self.stderr.write(f"{len(mismatches)} lot(s) do not match their ledger")
            sys.exit(1)
        self.stdout.write("ledger OK")
