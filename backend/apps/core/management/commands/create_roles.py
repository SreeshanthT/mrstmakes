from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand

from apps.core.permissions import ROLES


class Command(BaseCommand):
    help = "Create the four staff role groups (Owner, Production, Packing, Support)."

    def handle(self, *args, **options):
        for name in ROLES:
            _, created = Group.objects.get_or_create(name=name)
            self.stdout.write(f"{'created' if created else 'exists'}: {name}")
