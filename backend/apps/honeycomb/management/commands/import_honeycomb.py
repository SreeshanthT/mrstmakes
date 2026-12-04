from django.core.management.base import BaseCommand, CommandError

from apps.core.exceptions import DomainError
from apps.honeycomb import importer


class Command(BaseCommand):
    help = ("Import the old honeycomb app once: its frame sizes, orders and files (docs/honeycomb.md). Point it at "
            "a copy of the old DATA_DIR (db.sqlite3 and private/). Running it again skips what is imported.")

    def add_arguments(self, parser):
        parser.add_argument("data_dir", help="The old app's DATA_DIR (holds db.sqlite3 and private/)")
        parser.add_argument("--dry-run", action="store_true", help="Check and report; write nothing")

    def handle(self, *args, data_dir, dry_run, **options):
        try:
            summary = importer.run(data_dir, dry_run=dry_run)
        except DomainError as exc:
            raise CommandError(str(exc)) from exc
        for line in summary.lines():
            self.stdout.write(line)
        if summary.failed:
            raise CommandError(f"{len(summary.failed)} order(s) could not be imported; see above")
