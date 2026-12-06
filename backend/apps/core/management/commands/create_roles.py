from django.core.management.base import BaseCommand

from apps.core import audit
from apps.core.roles import sync_roles


class Command(BaseCommand):
    help = ("Create the staff role groups (Owner, Production Manager, Packing, Support) with their default "
            "permissions. Existing groups are kept as they are unless --reset is given.")

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="put every default group back to its default permissions")

    def handle(self, *args, reset=False, **options):
        for name, state in sync_roles(reset=reset, audit_log=audit.log).items():
            self.stdout.write(f"{state}: {name}")
