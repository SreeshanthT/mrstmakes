"""LithophaneQuote table rules (docs/05 "lithophane_quote"; #162)."""
import datetime
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from apps.catalog import services as catalog
from apps.catalog.models import Product
from apps.store.models import LithophaneQuote


class QuoteModelTests(TestCase):
    def setUp(self):
        product = Product.objects.create(sku="LITHO-A5", name="Lithophane", category="lithophane",
                                         tracking_level="unit")
        self.size = catalog.create_size(actor=None, name="10 x 15 cm", width_mm=Decimal("100"),
                                        height_mm=Decimal("150"), product=product)
        self.expires = timezone.now() + datetime.timedelta(days=7)

    def quote(self, **kw):
        return LithophaneQuote.objects.create(size=self.size, expires_at=self.expires, **kw)

    def refused(self, **kw):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.quote(**kw)

    def test_a_new_quote_waits_for_its_upload_with_a_random_token(self):
        a, b = self.quote(), self.quote()
        self.assertEqual(a.status, "awaiting_upload")
        self.assertNotEqual(a.token, b.token)
        self.assertEqual(a.token.version, 4)

    def test_tokens_are_unique(self):
        a = self.quote()
        self.refused(token=a.token)

    def test_ready_and_ordered_need_the_final_figures(self):
        figures = {"final_price": Decimal("499"), "final_grams": Decimal("36.8"), "final_minutes": 247}
        for status in ("ready", "ordered"):
            with self.subTest(status):
                self.refused(status=status)
                self.refused(status=status, final_price=Decimal("499"))
        ready = self.quote(status="ready", **figures)
        self.assertEqual(ready.final_minutes, 247)

    def test_ordered_needs_acceptance_and_consent(self):
        figures = {"final_price": Decimal("499"), "final_grams": Decimal("36.8"), "final_minutes": 247}
        now = timezone.now()
        self.refused(status="ordered", **figures)
        self.refused(status="ordered", price_accepted_at=now, **figures)
        self.quote(status="ordered", price_accepted_at=now, consent_at=now, **figures)

    def test_failed_needs_a_reason(self):
        self.refused(status="failed")
        self.quote(status="failed", failure_reason="The slicer took longer than 600 s.")

    def test_negative_amounts_and_unknown_status_are_refused(self):
        for kw in ({"est_volume_mm3": Decimal("-500")}, {"est_detail_mm": Decimal("-1")}, {"est_price": Decimal("-1")}, {"est_grams": Decimal("-1")}, {"final_price": Decimal("-1")},
                   {"final_grams": Decimal("-0.5")}, {"status": "paid"}):
            with self.subTest(kw):
                self.refused(**kw)
