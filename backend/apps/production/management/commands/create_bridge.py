from django.core.management.base import BaseCommand, CommandError

from apps.production.bridge import hash_token, new_token
from apps.production.models import Bridge


class Command(BaseCommand):
    help = ("Create a printer bridge login and print its token once (only a hash is stored). "
            "--rotate gives an existing bridge a new token (it stays active or inactive as it was); "
            "--deactivate switches it off and --activate on again.")

    def add_arguments(self, parser):
        parser.add_argument("name")
        parser.add_argument("--rotate", action="store_true")
        parser.add_argument("--deactivate", action="store_true")
        parser.add_argument("--activate", action="store_true")

    def handle(self, *args, name, rotate=False, deactivate=False, activate=False, **options):
        bridge = Bridge.objects.filter(name=name).first()
        if deactivate or activate:
            if bridge is None:
                raise CommandError(f"No bridge called {name!r}")
            bridge.active = bool(activate)
            bridge.save(update_fields=["active"])
            self.stdout.write(f"{'activated' if activate else 'deactivated'}: {name}")
            return
        if bridge is not None and not rotate:
            raise CommandError(f"A bridge called {name!r} exists; use --rotate for a new token")
        token = new_token()
        if bridge is None:
            Bridge.objects.create(name=name, token_hash=hash_token(token))
        else:
            bridge.token_hash = hash_token(token)
            bridge.save(update_fields=["token_hash"])
            if not bridge.active:
                self.stdout.write("Note: this bridge is deactivated; use --activate to switch it on.")
        self.stdout.write(f"Bridge {name!r}. Its token (shown once, keep it on the shop PC only):")
        self.stdout.write(token)
