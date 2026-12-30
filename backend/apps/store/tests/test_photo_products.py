"""Which photo products the store sells (#385): only line art by default, the others while they are researched refuse a
customer's new photo piece, and nothing else."""
from unittest import mock

from django.core.cache import cache

from apps.core.models import Setting
from apps.core.services import photo_products_on_sale, update_settings
from apps.core.tests.factories import make_user, put_on_sale
from apps.honeycomb import services as honeycomb
from apps.honeycomb.models import FrameSize, HoneycombQuote
from apps.honeycomb.tests.test_quotes import BASE, QuoteFixture
from apps.store.models import LithophaneQuote

STORE = "/api/v1/store/"


class PhotoProductTests(QuoteFixture):
    def post(self, path, body):
        return self.client.post(f"{STORE}{path}", body, format="json")

    def refused(self, res):
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "not_on_sale"), res.data)

    def frame(self, style):
        return FrameSize.objects.filter(style=style, active=True).order_by("sort_order").first()

    def test_only_line_art_is_on_sale_by_default(self):
        self.assertEqual(self.client.get(f"{STORE}photo-products/").data, {"on_sale": ["line"]})

    def test_the_owner_switches_a_product_in_settings(self):
        owner = make_user()
        self.client.force_authenticate(owner)
        res = self.client.patch("/api/v1/settings/", {"store_duo_status": "on_sale", "store_line_status": "researching"},
                                format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(self.client.get(f"{STORE}photo-products/").data, {"on_sale": ["duo"]})
        res = self.client.patch("/api/v1/settings/", {"store_duo_status": "maybe"}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_a_broken_stored_value_is_not_on_sale(self):
        Setting.objects.create(key="store_line_status", value="yes")
        self.assertEqual(photo_products_on_sale(), [])

    def test_the_options_keep_their_frames_and_say_whether_they_are_sold(self):
        for style, sold in (("line", True), ("honeycomb", False), ("duo", False)):
            data = self.client.get(f"{BASE}options/?style={style}").data
            self.assertEqual(data["on_sale"], sold, style)
            self.assertTrue(data["frames"], style)  # the panel's design tuning reads them
        self.assertFalse(self.client.get(f"{STORE}lithophane/options/").data["on_sale"])
        update_settings(actor=make_user(), changes={"store_lithophane_status": "on_sale"})  # never a stale answer
        self.assertTrue(self.client.get(f"{STORE}lithophane/options/").data["on_sale"])

    def test_a_researching_honeycomb_takes_no_estimate_and_no_price(self):
        for style in ("honeycomb", "duo"):
            frame = self.frame(style)
            figures = {"frame": frame.pk, "lattice_mm2": "9000", "wall_mm": "9000"}
            self.refused(self.post("honeycomb/estimate/", {**figures, "orient": "portrait"}))
            quote = self.uploaded()
            HoneycombQuote.objects.filter(pk=quote.pk).update(status="ready")
            self.refused(self.post(f"honeycomb/quotes/{quote.token}/price/", {**figures, "settings": {}}))
            quote.refresh_from_db()
            self.assertEqual(quote.status, "ready")

    def test_a_photo_is_refused_only_when_no_honeycomb_product_is_sold(self):
        self.assertEqual(self.create().status_code, 201)
        update_settings(actor=make_user(), changes={"store_line_status": "researching"})
        before = HoneycombQuote.objects.count()
        self.refused(self.create())
        self.assertEqual(HoneycombQuote.objects.count(), before)

    def test_a_researching_lithophane_takes_no_estimate_and_no_quote(self):
        from apps.catalog.models import LithophaneSize

        size = LithophaneSize.objects.filter(active=True).first() or self.lithophane_size()
        figures = {"size": size.pk, "volume_mm3": "20000", "detail_mm": "100"}
        self.refused(self.post("lithophane/estimate/", figures))
        self.refused(self.post("lithophane/quotes/", {
            **figures, "params": {}, "photo_content_type": "image/jpeg",
            "preview_content_type": "image/png", "consent": True, "turnstile_token": "test-pass"}))
        self.assertFalse(LithophaneQuote.objects.exists())

    def lithophane_size(self):
        from apps.catalog.models import LithophaneSize, Product

        product = Product.objects.create(sku="LITHO-T", name="Lithophane", category="lithophane", tracking_level="unit")
        return LithophaneSize.objects.create(name="Test", width_mm=100, height_mm=100, product=product)

    def test_staff_still_test_slice_a_researching_frame(self):
        with mock.patch.object(honeycomb, "_start_pricing") as start:
            quote = honeycomb.start_test_slice(self.frame("honeycomb"))
        self.assertTrue(quote.is_test)
        start.assert_called_once()

    def test_the_panel_sees_which_sizes_are_researching(self):
        size = self.lithophane_size()
        self.client.force_authenticate(make_user())
        sold = lambda: {f["style"]: f["on_sale"] for f in self.client.get("/api/v1/honeycomb/frame-sizes/").data["results"]}  # noqa: E731
        self.assertEqual(sold(), {"line": True, "honeycomb": False, "duo": False})
        self.assertFalse(self.client.get(f"/api/v1/lithophane-sizes/{size.pk}/").data["on_sale"])
        put_on_sale()
        cache.clear()
        self.assertEqual(set(sold().values()), {True})
        self.assertTrue(self.client.get(f"/api/v1/lithophane-sizes/{size.pk}/").data["on_sale"])
