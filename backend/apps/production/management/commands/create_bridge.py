from django.core.management.base import BaseCommand, CommandError

from apps.production.bridge import hash_token, new_token
from apps.production.models import Bridge


class Command(BaseCommand):
    help = ("Create a printer bridge login and print its token once (only a hash is stored). "
            "--rotate gives an existing bridge a new token; --deactivate switches it off.")

    def add_arguments(self, parser):
        parser.add_argument("name")
        parser.add_argument("--rotate", action="store_true")
        parser.add_argument("--deactivate", action="store_true")

    def handle(self, *args, name, rotate=False, deactivate=False, **options):
        bridge = Bridge.objects.filter(name=name).first()
        if deactivate:
            if bridge is None:
                raise CommandError(f"No bridge called {name!r}")
            bridge.active = False
            bridge.save(update_fields=["active"])
            self.stdout.write(f"deactivated: {name}")
            return
        if bridge is not None and not rotate:
            raise CommandError(f"A bridge called {name!r} exists; use --rotate for a new token")
        token = new_token()
        if bridge is None:
            Bridge.objects.create(name=name, token_hash=hash_token(token))
        else:
            bridge.token_hash, bridge.active = hash_token(token), True
            bridge.save(update_fields=["token_hash", "active"])
        self.stdout.write(f"Bridge {name!r}. Its token (shown once, keep it on the shop PC only):")
        self.stdout.write(token)
