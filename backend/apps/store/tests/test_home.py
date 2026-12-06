"""The store home page: workshop cards kept by staff, and the Trending row of designs of both kinds (docs/06
"GET /store/home/", "/store-showcase/"; #300)."""
import tempfile
from decimal import Decimal

from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase

from apps.catalog.models import DesignSlice, LithophaneSize, Product
from apps.core import storage
from apps.core.models import AuditLog
from apps.core.tests.factories import make_user
from apps.honeycomb.models import FrameSize, HoneycombDesign, HoneycombDesignPrice, HoneycombQuote
from apps.store.models import StoreShowcase

ADMIN = "/api/v1/store-showcase/"
HOME = "/api/v1/store/home/"


class Fixture(APITestCase):
    def setUp(self):
        # the desk-stand frames need their stand to be offered (#327): 0 g and 0 min keep the prices tested here
        FrameSize.objects.filter(style="honeycomb").update(stand_grams=0, stand_minutes=0)
        cache.clear()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = override_settings(MEDIA_ROOT=tmp.name, AWS_STORAGE_BUCKET="")
        override.enable()
        self.addCleanup(override.disable)
        self.client.force_authenticate(make_user())


class ShowcaseAdminTests(Fixture):
    def test_create_edit_and_audit(self):
        res = self.client.post(ADMIN, {"title": "  Custom   keychains ", "text": "Your name, printed.",
                                       "link": "/photo/lithophane", "badge": "new", "sort": 2}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual((res.data["title"], res.data["badge"], res.data["image_url"]), ("Custom keychains", "new", None))
        res = self.client.patch(f"{ADMIN}{res.data['id']}/", {"badge": "coming_soon", "active": False}, format="json")
        self.assertEqual((res.status_code, res.data["badge"], res.data["active"]), (200, "coming_soon", False))
        self.assertEqual(AuditLog.objects.filter(table_name="store_showcase").count(), 2)

    def test_the_link_stays_in_the_store_and_the_title_is_needed(self):
        for link in ("https://evil.example", "//evil.example", "javascript:alert(1)", "photo"):
            res = self.client.post(ADMIN, {"title": "Toys", "link": link}, format="json")
            self.assertEqual(res.status_code, 400, link)
            self.assertIn("link", res.data["error"]["fields"])
        self.assertEqual(self.client.post(ADMIN, {"title": "   "}, format="json").status_code, 400)
        self.assertEqual(self.client.post(ADMIN, {"title": "Toys", "badge": "hot"}, format="json").status_code, 400)
        self.assertEqual(self.client.post(ADMIN, {"title": "Toys", "link": ""}, format="json").status_code, 201)

    def test_picture_in_two_steps(self):
        item = StoreShowcase.objects.create(title="Toys")
        self.assertEqual(self.client.post(f"{ADMIN}{item.pk}/image/", {"content_type": "image/gif"},
                                          format="json").status_code, 400)
        self.assertEqual(self.client.post(f"{ADMIN}{item.pk}/image/confirm/").data["error"]["code"], "no_pending_image")
        res = self.client.post(f"{ADMIN}{item.pk}/image/", {"content_type": "image/png"}, format="json")
        self.assertIn("upload_url", res.data)
        self.assertEqual(self.client.post(f"{ADMIN}{item.pk}/image/confirm/").data["error"]["code"], "image_missing")
        item.refresh_from_db()
        storage.put_bytes(item.image_pending_key, b"png", "image/png")
        with self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(f"{ADMIN}{item.pk}/image/confirm/")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertTrue(res.data["image_url"])
        self.assertNotIn("image_key", res.data)

    def test_view_only_staff_can_list_but_not_change(self):
        item = StoreShowcase.objects.create(title="Toys")
        self.client.force_authenticate(make_user("viewer", perms=["store.view_storeshowcase"]))
        self.assertEqual(self.client.get(ADMIN).status_code, 200)
        self.assertEqual(self.client.post(ADMIN, {"title": "X"}, format="json").status_code, 403)
        self.assertEqual(self.client.patch(f"{ADMIN}{item.pk}/", {"title": "X"}, format="json").status_code, 403)
        self.assertEqual(self.client.post(f"{ADMIN}{item.pk}/image/", {"content_type": "image/png"},
                                          format="json").status_code, 403)
        self.assertEqual(self.client.post(f"{ADMIN}{item.pk}/image/confirm/").status_code, 403)

    def test_the_database_keeps_links_inside_the_store(self):
        from django.db import IntegrityError, transaction

        for link in ("/\evil.example", "/ /evil", "//evil.example", "https://evil.example"):
            with self.assertRaises(IntegrityError, msg=link), transaction.atomic():
                StoreShowcase.objects.create(title="Bad", link=link)
        StoreShowcase.objects.create(title="Good", link="/photo/honeycomb?x=1")

    def test_only_the_owner_by_default(self):
        item = StoreShowcase.objects.create(title="Toys")
        for role in ("Production Manager", "Support", "Packing"):
            self.client.force_authenticate(make_user(f"u-{role}", role=role))
            self.assertEqual(self.client.get(ADMIN).status_code, 403, role)
            self.assertEqual(self.client.patch(f"{ADMIN}{item.pk}/", {"title": "X"}, format="json").status_code, 403)
        self.client.force_authenticate(None)
        self.assertIn(self.client.get(ADMIN).status_code, (401, 403))


class HomeTests(Fixture):
    def lithophane_design(self, name, *, featured=True, sort=0, price=Decimal("349")):
        holder = Product.objects.create(sku=f"SZ-{name}", name="Size", category="lithophane", tracking_level="unit")
        size = LithophaneSize.objects.create(name=f"A5 {name}", width_mm=100, height_mm=150, product=holder)
        design = Product.objects.create(sku=f"DSN-{name}", name=name, category="lithophane", tracking_level="unit",
                                        is_design=True, design_image_key=f"catalog/designs/{name}.png",
                                        store_published=True, store_featured=featured, store_sort=sort)
        DesignSlice.objects.create(product=design, size=size, status="ready", grams=40, minutes=100,
                                   suggested_price=price)
        return design

    def honeycomb_design(self, name, *, featured=True, sort=0, price=Decimal("1899")):
        design = HoneycombDesign.objects.create(name=name, art_key=f"catalog/honeycomb-designs/{name}.jpg",
                                                prepared_key="p.png", status="ready", published=True,
                                                featured=featured, sort=sort)
        frame = FrameSize.objects.get(name="Small", shape="rect", style="honeycomb")
        quote = HoneycombQuote.objects.create(is_test=True, design=design, status="priced", final_price=price,
                                              frame=frame, expires_at="2126-01-01T00:00:00Z")
        HoneycombDesignPrice.objects.create(design=design, frame=frame, quote=quote)
        return design

    def test_trending_mixes_both_kinds_by_position_with_the_lowest_price(self):
        self.lithophane_design("Moon", sort=2)
        self.lithophane_design("Hidden", featured=False)
        self.honeycomb_design("Lotus", sort=1)
        self.honeycomb_design("Aster")  # no position: after the numbered ones
        self.honeycomb_design("Quiet", featured=False)
        self.client.force_authenticate(None)
        data = self.client.get(HOME).data
        self.assertEqual([(d["kind"], d["name"]) for d in data["featured"]],
                         [("honeycomb", "Lotus"), ("lithophane", "Moon"), ("honeycomb", "Aster")])
        moon = data["featured"][1]
        self.assertEqual(moon["from_price"], "349.00")
        self.assertTrue(moon["image_url"])
        self.assertEqual(data["featured"][0]["from_price"], "1899.00")
        self.assertEqual(data["featured"][0]["style"], "honeycomb")
        self.assertNotIn("key", str(data))
        self.assertNotIn("sort", data["featured"][0])

    def test_only_designs_on_sale_and_active_cards(self):
        moon = self.lithophane_design("Moon")
        Product.objects.filter(pk=moon.pk).update(store_featured=False, store_published=False)
        lotus = self.honeycomb_design("Lotus")
        HoneycombDesignPrice.objects.filter(design=lotus).update(quote=None)  # not priced anywhere
        StoreShowcase.objects.create(title="Toys", badge="coming_soon", sort=2)
        StoreShowcase.objects.create(title="Keychains", link="/photo/lithophane", sort=1,
                                     image_key="store/showcase/1/k.png")
        StoreShowcase.objects.create(title="Old", active=False)
        self.client.force_authenticate(None)
        data = self.client.get(HOME).data
        self.assertEqual(data["featured"], [])
        self.assertEqual([c["title"] for c in data["showcase"]], ["Keychains", "Toys"])
        keychains, toys = data["showcase"]
        self.assertEqual((keychains["link"], bool(keychains["image_url"])), ("/photo/lithophane", True))
        self.assertEqual((toys["link"], toys["image_url"], toys["badge"]), (None, None, "coming_soon"))
