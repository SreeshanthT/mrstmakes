from django.core.management.base import BaseCommand, CommandError

from apps.inventory.services import run_ledger_check


class Command(BaseCommand):
    help = "Rebuild every stock lot from its movements; list mismatches and exit 1 if there are any."

    def handle(self, *args, **options):
        mismatches = run_ledger_check()
        for m in mismatches:
            self.stdout.write(f"lot {m['lot_id']}: cached {m['cached']} ledger {m['ledger']}")
        if mismatches:
            raise CommandError(f"{len(mismatches)} lot(s) do not match their ledger", returncode=1)
        self.stdout.write("ledger OK")
