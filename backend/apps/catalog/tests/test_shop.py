"""The shop (#338): the Owner's store price and listing; the store's list and product page, with stock and no costs."""
import tempfile
from decimal import Decimal

from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase

from apps.catalog.models import Product, ProductImage
from apps.core.models import AuditLog
from apps.core.tests.factories import finished_batch_lot, make_printer, make_product, make_spool, make_user
from apps.sales.models import Channel

URL = "/api/v1/products/"
SHOP = "/api/v1/store/shop/"


class ShopTests(APITestCase):
    def setUp(self):
        cache.clear()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = override_settings(MEDIA_ROOT=tmp.name, AWS_STORAGE_BUCKET="")
        override.enable()
        self.addCleanup(override.disable)
        Channel.objects.update_or_create(code="website", defaults={"kind": Channel.Kind.STORE,
                                                                   "commission_pct": Decimal("2"), "active": True})
        self.owner = make_user()
        self.client.force_authenticate(self.owner)
        self.dino = make_product("DSK-001", store_description="A desk dinosaur.",
                                 specs=[{"label": "Size", "value": "8 cm"}])

    def photo(self, product, alt=""):
        return ProductImage.objects.create(product=product, key=f"catalog/products/{product.pk}/a.png", alt=alt,
                                           ready=True, sort_order=1)

    def shop(self, product, **body):
        return self.client.post(f"{URL}{product.pk}/shop/", body, format="json")

    def test_listing_needs_a_price_a_photo_and_batch_tracking(self):
        res = self.shop(self.dino, shop_published=True)
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["shop_published"]))
        self.assertEqual(self.client.get(f"{URL}{self.dino.pk}/").data["shop_problem"], "Set a store price first.")
        res = self.shop(self.dino, store_price="499.00", shop_published=True)
        self.assertIn("photo", res.data["error"]["fields"]["shop_published"][0])
        self.photo(self.dino)
        res = self.shop(self.dino, store_price="499.00", shop_published=True)
        self.assertEqual((res.status_code, res.data["store_price"], res.data["shop_published"]),
                         (200, "499.00", True), res.data)
        self.assertTrue(AuditLog.objects.filter(table_name="catalog_product", after_json__shop_published=True)
                        .exists())
        # clearing the price unlists it; a price out of range is refused
        res = self.shop(self.dino, store_price=None)
        self.assertEqual((res.data["store_price"], res.data["shop_published"]), (None, False))
        self.assertEqual(self.shop(self.dino, store_price="0.50").status_code, 400)
        # a unit-tracked product is made to order, never sold from stock
        unit = make_product("HC-1", tracking_level="unit")
        self.photo(unit)
        res = self.shop(unit, store_price="999.00", shop_published=True)
        self.assertIn("batch-tracked", res.data["error"]["fields"]["shop_published"][0])
        # the price and the listing are never set by a plain edit
        self.client.patch(f"{URL}{self.dino.pk}/", {"store_price": "1.00", "shop_published": True}, format="json")
        self.dino.refresh_from_db()
        self.assertEqual((self.dino.store_price, self.dino.shop_published), (None, False))

    def test_only_the_owner_prices_and_the_suggestion_is_for_costs_only(self):
        finished_batch_lot(self.owner, self.dino, make_printer(), make_spool(), qty=9, good=9)
        suggested = self.client.get(f"{URL}{self.dino.pk}/").data["suggested_store_price"]
        self.assertEqual(suggested["from"], "batch")
        self.assertTrue(suggested["price"].endswith("9.00"))
        pm = make_user("pm", role="Production Manager")
        self.client.force_authenticate(pm)
        self.assertIsNone(self.client.get(f"{URL}{self.dino.pk}/").data["suggested_store_price"])
        self.assertEqual(self.shop(self.dino, store_price="499.00").status_code, 403)

    def test_the_store_lists_what_is_listed_with_stock_and_no_costs(self):
        self.photo(self.dino, alt="Dino, side")
        self.shop(self.dino, store_price="499.00", shop_published=True)
        stand = Product.objects.create(sku="STAND-1-P", name="Desk stand", category="accessory")
        self.photo(stand)
        self.shop(stand, store_price="199.00", shop_published=True)
        hidden = make_product("CUBE", name="Cube")
        self.photo(hidden)
        self.shop(hidden, store_price="299.00")  # priced, not listed
        finished_batch_lot(self.owner, stand, make_printer(), make_spool(), qty=2, good=2)
        self.client.force_authenticate(None)
        data = self.client.get(SHOP).data
        self.assertEqual(data["categories"], ["decor", "accessory"])
        self.assertEqual([(p["sku"], p["price"], p["in_stock"]) for p in data["products"]],
                         [("STAND-1-P", "199.00", True), ("DSK-001", "499.00", False)])
        self.assertEqual([p["sku"] for p in self.client.get(SHOP, {"category": "decor"}).data["products"]],
                         ["DSK-001"])
        one = self.client.get(f"{SHOP}STAND-1-P/").data
        self.assertEqual((one["in_stock"], one["few_left"], len(one["images"])), (True, True, 1))
        dino = self.client.get(f"{SHOP}DSK-001/").data
        self.assertEqual((dino["description"], dino["specs"], dino["images"][0]["alt"]),
                         ("A desk dinosaur.", [{"label": "Size", "value": "8 cm"}], "Dino, side"))
        for body in (data, one, dino):
            self.assertNotIn("cost", str(body).lower())
        self.assertEqual(self.client.get(f"{SHOP}CUBE/").status_code, 404)
        # made inactive: off the shop at once
        Product.objects.filter(pk=self.dino.pk).update(active=False)
        self.assertEqual(self.client.get(f"{SHOP}DSK-001/").status_code, 404)
