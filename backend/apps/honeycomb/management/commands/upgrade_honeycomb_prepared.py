"""Give old prepared photos the line-art ink (#328): a quote prepared before #308 stored an 'LA' image (tone and
subject only), so the store could not draw it as line art or black & white. Run once on the honeycomb worker (it
has OpenCV): `python manage.py upgrade_honeycomb_prepared`. Each such image of a quote still open is rewritten in
place as RGBA (engine.upgrade_prepared); a quote's own files are the only ones touched."""
import io

from django.core.management.base import BaseCommand

OPEN = ("ready", "pricing", "priced")


class Command(BaseCommand):
    help = "Rewrite old LA prepared photos of open honeycomb quotes as RGBA with the line-art ink."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Only count what would be upgraded.")

    def handle(self, *args, dry_run=False, **options):
        from PIL import Image

        from apps.core import storage
        from apps.honeycomb import engine
        from apps.honeycomb.models import HoneycombQuote

        upgraded = kept = missing = 0
        for quote in HoneycombQuote.objects.filter(status__in=OPEN).exclude(prepared_key="").iterator():
            try:
                data = storage.read_bytes(quote.prepared_key)
            except Exception:  # noqa: BLE001 - a file gone with its quote is not this command's to fix
                missing += 1
                continue
            with Image.open(io.BytesIO(data)) as image:
                if image.mode == "RGBA":
                    kept += 1
                    continue
                if not dry_run:
                    out = io.BytesIO()
                    engine.upgrade_prepared(image.copy()).save(out, "PNG")
                    storage.put_bytes(quote.prepared_key, out.getvalue(), "image/png")
            upgraded += 1
        verb = "Would upgrade" if dry_run else "Upgraded"
        self.stdout.write(f"{verb} {upgraded} prepared photos; {kept} already had the ink; {missing} missing.")
