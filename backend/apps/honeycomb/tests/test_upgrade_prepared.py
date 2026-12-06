"""manage.py upgrade_honeycomb_prepared (#328): old LA prepared photos of open quotes get the line-art ink."""
import datetime
import io
import tempfile

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image

from apps.core import storage
from apps.honeycomb.models import HoneycombQuote
from apps.honeycomb.tests.test_engine import prepared


def png(image) -> bytes:
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


class UpgradePreparedTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = override_settings(MEDIA_ROOT=tmp.name, AWS_STORAGE_BUCKET="")
        override.enable()
        self.addCleanup(override.disable)
        rgba = prepared()
        later = timezone.now() + datetime.timedelta(days=1)
        self.rows = {}
        for name, status, image in (("old", "ready", rgba.convert("LA")), ("new", "priced", rgba),
                                    ("expired", "expired", rgba.convert("LA"))):
            quote = HoneycombQuote.objects.create(status=status, expires_at=later, prepared_key=f"hc/{name}.png",
                                                 final_price=100 if status == "priced" else None)
            storage.put_bytes(quote.prepared_key, png(image), "image/png")
            self.rows[name] = quote

    def mode(self, name):
        with Image.open(io.BytesIO(storage.read_bytes(self.rows[name].prepared_key))) as image:
            return image.mode

    def test_old_photos_of_open_quotes_get_the_ink(self):
        out = io.StringIO()
        call_command("upgrade_honeycomb_prepared", "--dry-run", stdout=out)
        self.assertIn("Would upgrade 1", out.getvalue())
        self.assertEqual(self.mode("old"), "LA")
        out = io.StringIO()
        call_command("upgrade_honeycomb_prepared", stdout=out)
        self.assertIn("Upgraded 1 prepared photos; 1 already had the ink", out.getvalue())
        self.assertEqual((self.mode("old"), self.mode("new"), self.mode("expired")), ("RGBA", "RGBA", "LA"))
        with Image.open(io.BytesIO(storage.read_bytes(self.rows["old"].prepared_key))) as image:
            self.assertGreater(image.getchannel("G").getextrema()[1], 0)  # the ink
