"""Ready-made honeycomb designs: art → prepared → priced at every frame → on sale → a customer's quote → order
(docs/06 "/honeycomb/designs/"; #298). The engine's cut-out and part build are stand-ins (no OpenCV, rembg or
manifold here); the cell maths, pricing chain and checkout are the real ones; the slicer is mocked."""
import datetime
import io
import zipfile
from decimal import Decimal
from unittest import mock

from django.utils import timezone
from PIL import Image

from apps.core import storage
from apps.core.models import AuditLog
from apps.core.tests.factories import default_photo_products, make_user
from apps.honeycomb import engine, services
from apps.honeycomb.models import FrameSize, HoneycombDesign, HoneycombDesignPrice, HoneycombQuote
from apps.honeycomb.tests.test_exact_price import SLICER, PriceFixture, answer
from apps.honeycomb.tests.test_quotes import jpeg
from apps.store.tests.helpers import sign_in

DESIGNS = "/api/v1/honeycomb/designs/"
STORE = "/api/v1/store/"
PREVIEW = b"\x89PNG\r\n\x1a\n" + b"print preview"


def stand_in_prepare(photo, **kwargs):
    with Image.open(services.REFERENCE) as image:
        return image.copy()


def stand_in_build(la, settings, spec, label):
    return {f"{label}_panel.stl": b"solid panel"}, Image.new("RGB", (8, 8)), {"settings": settings}


def stand_in_package(parts, preview, stats, spec):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, stl in parts.items():
            z.writestr(name, stl)
        z.writestr("preview.png", PREVIEW)
    return buf.getvalue()


class DesignFixture(PriceFixture):
    def setUp(self):
        super().setUp()
        default_photo_products()  # designs are priced and sold while their product is researched (#385)
        for target, fake in ((engine, ("prepare", stand_in_prepare)), (engine, ("build_parts", stand_in_build)),
                             (engine, ("package", stand_in_package))):
            patcher = mock.patch.object(target, fake[0], side_effect=fake[1])
            patcher.start()
            self.addCleanup(patcher.stop)
        self.owner = make_user()
        self.client.force_authenticate(self.owner)
        # two frames on offer keep the chain short; the others are not
        FrameSize.objects.exclude(pk__in=[self.small.pk, self.large.pk]).update(active=False)

    def make(self, **over):
        res = self.client.post(DESIGNS, {"name": "Lotus", "description": "A soft lotus.", "orient": "portrait",
                                         **over}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        return HoneycombDesign.objects.get(pk=res.data["id"])

    def upload_art(self, design, slicer=None):
        res = self.client.post(f"{DESIGNS}{design.pk}/art/", {"content_type": "image/jpeg"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertIn("upload_url", res.data)
        design.refresh_from_db()
        storage.put_bytes(design.art_pending_key, jpeg(), "image/jpeg")
        with mock.patch(SLICER, **(slicer or {"return_value": answer()})), \
                self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(f"{DESIGNS}{design.pk}/art/confirm/")
        self.assertEqual(res.status_code, 202, res.data)
        design.refresh_from_db()
        return design

    def on_sale(self, **over):
        design = self.upload_art(self.make(**over))
        res = self.client.patch(f"{DESIGNS}{design.pk}/", {"published": True}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        return design


class DesignPipelineTests(DesignFixture):
    def test_art_is_prepared_then_priced_at_every_frame_that_offers_its_orientation(self):
        design = self.upload_art(self.make())
        self.assertEqual((design.status, design.failure_reason), ("ready", ""))
        self.assertTrue(storage.exists(design.prepared_key) and storage.exists(design.art_key))
        self.assertEqual(design.art_pending_key, "")
        prices = self.client.get(f"{DESIGNS}{design.pk}/prices/").data
        self.assertEqual([p["frame"]["name"] for p in prices], ["Small", "Large"])
        self.assertTrue(all(p["status"] == "priced" and p["price"] and p["zip_url"] for p in prices), prices)
        self.assertEqual(prices[0]["price"], prices[0]["suggested_price"])
        # the pricing quotes are staff-only: no customer path, purge or frame test slice sees them
        quote = HoneycombDesignPrice.objects.get(design=design, frame=self.small).quote
        self.assertTrue(quote.is_test and quote.design_id == design.pk)
        self.assertEqual(self.client.get(f"/api/v1/store/honeycomb/quotes/{quote.token}/").status_code, 404)
        self.assertIsNone(services.last_test(self.small))
        services.purge_quotes(now=timezone.now() + datetime.timedelta(days=365))
        quote.refresh_from_db()
        self.assertEqual(quote.status, "priced")
        detail = self.client.get(f"{DESIGNS}{design.pk}/").data
        self.assertTrue(detail["art_url"] and detail["prepared_url"])
        self.assertNotIn("art_key", detail)

    def test_the_owners_price_wins_and_null_goes_back(self):
        design = self.upload_art(self.make())
        res = self.client.patch(f"{DESIGNS}{design.pk}/prices/", {"frame": self.small.pk, "price_override": "1999"},
                                format="json")
        self.assertEqual(res.status_code, 200, res.data)
        small = res.data[0]
        self.assertEqual((small["price_override"], small["price"]), ("1999.00", "1999.00"))
        res = self.client.patch(f"{DESIGNS}{design.pk}/prices/", {"frame": self.small.pk, "price_override": None},
                                format="json")
        self.assertEqual(res.data[0]["price"], res.data[0]["suggested_price"])
        self.assertTrue(AuditLog.objects.filter(table_name="honeycomb_design_price").exists())

    def test_repricing_replaces_the_old_quote_and_its_files(self):
        design = self.upload_art(self.make())
        old = HoneycombDesignPrice.objects.get(design=design, frame=self.small).quote
        old_zip = old.stl_zip_key
        with mock.patch(SLICER, return_value=answer(minutes=300)), self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(f"{DESIGNS}{design.pk}/reprice/")
        self.assertEqual(res.status_code, 202, res.data)
        row = HoneycombDesignPrice.objects.get(design=design, frame=self.small)
        self.assertNotEqual(row.quote_id, old.pk)
        self.assertFalse(HoneycombQuote.objects.filter(pk=old.pk).exists())
        self.assertFalse(storage.exists(old_zip))
        self.assertEqual(row.quote.status, "priced")

    def test_a_bill_of_materials_change_prices_the_design_again(self):
        from apps.catalog import services as catalog
        from apps.catalog.tests.test_bom import add_kit
        from apps.sales.services import quote_price

        design = self.upload_art(self.make())
        res = self.client.patch(f"{DESIGNS}{design.pk}/prices/", {"frame": self.large.pk, "price_override": "1999"},
                                format="json")
        self.assertEqual(res.status_code, 200, res.data)
        small = HoneycombDesignPrice.objects.get(design=design, frame=self.small).quote
        large = HoneycombDesignPrice.objects.get(design=design, frame=self.large).quote
        large_before = large.final_price
        # a customer's quote priced before keeps its price
        customer = HoneycombQuote.objects.create(status="priced", frame=self.small, final_grams=small.final_grams,
                                                 final_minutes=small.final_minutes, final_price=small.final_price,
                                                 expires_at=timezone.now() + datetime.timedelta(days=1))
        hook = add_kit(self.small, "250", name="Wall hook")
        small.refresh_from_db()
        large.refresh_from_db()
        want = quote_price(grams=small.final_grams, minutes=small.final_minutes, parts=self.small)["suggested_price"]
        self.assertEqual(small.final_price, want)
        self.assertGreater(want, customer.final_price)
        self.assertEqual(large.final_price, large_before)  # its frame does not use the hook
        customer.refresh_from_db()
        self.assertLess(customer.final_price, want)
        prices = {p["frame"]["name"]: p for p in self.client.get(f"{DESIGNS}{design.pk}/prices/").data}
        self.assertEqual(prices["Small"]["suggested_price"], str(want))
        self.assertEqual(prices["Large"]["price"], "1999.00")  # the Owner's own price stays
        catalog.update_component(actor=None, component_id=hook.pk, unit_cost=Decimal("0"))
        small.refresh_from_db()
        self.assertEqual(small.final_price, quote_price(grams=small.final_grams, minutes=small.final_minutes,
                                                        parts=self.small)["suggested_price"])
        self.assertLess(small.final_price, want)

    def test_a_frame_that_cannot_be_priced_says_why_and_the_rest_go_on(self):
        from apps.core.models import Setting

        Setting.objects.filter(key="store_pricing_printer").delete()  # the store cannot price at all
        design = self.upload_art(self.make())
        prices = self.client.get(f"{DESIGNS}{design.pk}/prices/").data
        self.assertTrue(all(p["status"] == "failed" and p["failure_reason"] for p in prices), prices)
        res = self.client.patch(f"{DESIGNS}{design.pk}/", {"published": True}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "design_not_ready"))

    def test_art_that_is_not_an_image_fails_the_design(self):
        design = self.make()
        self.client.post(f"{DESIGNS}{design.pk}/art/", {"content_type": "image/jpeg"}, format="json")
        design.refresh_from_db()
        storage.put_bytes(design.art_pending_key, b"not an image", "image/jpeg")
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(f"{DESIGNS}{design.pk}/art/confirm/")
        design.refresh_from_db()
        self.assertEqual(design.status, "failed")
        self.assertFalse(HoneycombDesignPrice.objects.filter(design=design).exists())

    def test_a_design_stuck_preparing_fails_on_read(self):
        design = self.make()
        HoneycombDesign.objects.filter(pk=design.pk).update(
            status="preparing", prepare_started_at=timezone.now() - datetime.timedelta(hours=1))
        data = self.client.get(f"{DESIGNS}{design.pk}/").data
        self.assertEqual(data["status"], "failed")
        self.assertIn("honeycomb worker", data["failure_reason"])

    def test_upload_rules(self):
        design = self.make()
        res = self.client.post(f"{DESIGNS}{design.pk}/art/", {"content_type": "image/gif"}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.client.post(f"{DESIGNS}{design.pk}/art/confirm/").data["error"]["code"],
                         "no_pending_image")
        self.client.post(f"{DESIGNS}{design.pk}/art/", {"content_type": "image/png"}, format="json")
        self.assertEqual(self.client.post(f"{DESIGNS}{design.pk}/art/confirm/").data["error"]["code"], "image_missing")


class DesignRuleTests(DesignFixture):
    def test_on_sale_needs_a_price_and_the_home_page_needs_on_sale(self):
        design = self.make()
        res = self.client.patch(f"{DESIGNS}{design.pk}/", {"published": True}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "design_not_ready"))
        design = self.upload_art(design)
        res = self.client.patch(f"{DESIGNS}{design.pk}/", {"featured": True}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "feature_needs_publish"))
        res = self.client.patch(f"{DESIGNS}{design.pk}/", {"published": True, "featured": True, "sort": 2},
                                format="json")
        self.assertEqual((res.status_code, res.data["featured"], res.data["sort"]), (200, True, 2))
        res = self.client.patch(f"{DESIGNS}{design.pk}/", {"published": False}, format="json")
        self.assertEqual((res.data["published"], res.data["featured"]), (False, False))

    def test_a_new_orientation_takes_it_off_sale_and_prices_it_again(self):
        design = self.on_sale()
        with mock.patch(SLICER, return_value=answer()), self.captureOnCommitCallbacks(execute=True):
            res = self.client.patch(f"{DESIGNS}{design.pk}/", {"orient": "landscape"}, format="json")
        self.assertEqual((res.status_code, res.data["published"]), (200, False))
        quote = HoneycombDesignPrice.objects.get(design=design, frame=self.small).quote
        self.assertEqual((quote.settings["orient"], quote.status), ("landscape", "priced"))

    def test_a_frame_not_offered_when_priced_never_sells_older_files(self):
        design = self.on_sale()
        HoneycombDesignPrice.objects.filter(design=design, frame=self.small).update(price_override=Decimal("999"))
        FrameSize.objects.filter(pk=self.large.pk).update(allow_landscape=False)
        with mock.patch(SLICER, return_value=answer()), self.captureOnCommitCallbacks(execute=True):
            self.client.patch(f"{DESIGNS}{design.pk}/", {"orient": "landscape"}, format="json")
        large = HoneycombDesignPrice.objects.get(design=design, frame=self.large)
        self.assertIsNone(large.quote)
        self.assertIn("Not offered", large.failure_reason)
        # the Owner's price was set for the portrait files
        self.assertIsNone(HoneycombDesignPrice.objects.get(design=design, frame=self.small).price_override)
        FrameSize.objects.filter(pk=self.large.pk).update(allow_landscape=True)  # offered again, not priced
        self.client.patch(f"{DESIGNS}{design.pk}/", {"published": True}, format="json")
        frames = self.client.get(f"{STORE}designs/?kind=honeycomb").data[0]["frames"]
        self.assertEqual([f["frame"]["name"] for f in frames], ["Small"])

    def test_repricing_takes_it_off_sale_until_the_new_prices_are_in(self):
        design = self.on_sale()
        with mock.patch(SLICER, return_value=answer()), self.captureOnCommitCallbacks(execute=True):
            self.client.post(f"{DESIGNS}{design.pk}/reprice/")
        design.refresh_from_db()
        self.assertFalse(design.published)

    def test_a_reprice_that_cannot_start_keeps_the_old_price(self):
        from apps.core.models import Setting

        design = self.upload_art(self.make())
        old = HoneycombDesignPrice.objects.get(design=design, frame=self.small).quote
        Setting.objects.filter(key="store_pricing_printer").delete()
        self.client.post(f"{DESIGNS}{design.pk}/reprice/")
        row = HoneycombDesignPrice.objects.get(design=design, frame=self.small)
        self.assertEqual(row.quote_id, old.pk)
        small = self.client.get(f"{DESIGNS}{design.pk}/prices/").data[0]
        self.assertEqual(small["status"], "priced")
        self.assertIn("Could not price again", small["failure_reason"])

    def test_line_art_style_prices_again_and_shows_in_the_store(self):
        design = self.on_sale()
        # line art is its own product (#327): the design moves to the line-art frames
        line_small = FrameSize.objects.get(name="Small", shape="rect", style="line")
        FrameSize.objects.filter(pk=line_small.pk).update(active=True)
        HoneycombDesignPrice.objects.filter(design=design).update(price_override=Decimal("1999"))
        with mock.patch(SLICER, return_value=answer()), self.captureOnCommitCallbacks(execute=True):
            res = self.client.patch(f"{DESIGNS}{design.pk}/", {"settings": {"style": "line", "mesh": 5}},
                                    format="json")
        self.assertEqual((res.status_code, res.data["published"], res.data["settings"]["style"]), (200, False, "line"))
        self.assertFalse(HoneycombDesignPrice.objects.filter(design=design, price_override__isnull=False).exists())
        self.assertIsNone(HoneycombDesignPrice.objects.get(design=design, frame=self.small).quote)
        quote = HoneycombDesignPrice.objects.get(design=design, frame=line_small).quote
        self.assertEqual((quote.settings["style"], quote.settings["mesh"]), ("line", 5.0))
        self.client.patch(f"{DESIGNS}{design.pk}/", {"published": True}, format="json")
        self.client.force_authenticate(None)
        data = self.client.get(f"{STORE}designs/?kind=honeycomb").data
        self.assertEqual(data[0]["style"], "line")

    def test_new_art_takes_it_off_sale_until_priced_again(self):
        design = self.on_sale()
        design = self.upload_art(design)
        self.assertEqual((design.status, design.published), ("ready", False))

    def test_a_black_and_white_design_is_sold_at_its_own_frames(self):
        FrameSize.objects.filter(style="duo").delete()  # the seeded ones (honeycomb/0020) have no profiles here
        duo_small, _ = services.copy_size(actor=None, size_id=self.small.pk, style="duo")
        design = self.on_sale(settings={"style": "duo", "dark": 0.5})
        self.assertEqual((design.settings["style"], design.settings["dark"]), ("duo", 0.5))
        rows = {row.frame_id: row for row in HoneycombDesignPrice.objects.filter(design=design)}
        self.assertEqual(set(rows), {duo_small.pk})  # not the desk-stand frames
        self.assertEqual(rows[duo_small.pk].quote.settings["style"], "duo")
        self.client.force_authenticate(None)
        for style, names in (("duo", ["Lotus"]), ("line", []), ("honeycomb", []), (None, ["Lotus"])):
            with self.subTest(style):
                data = self.client.get(f"{STORE}designs/?kind=honeycomb" + (f"&style={style}" if style else "")).data
                self.assertEqual([d["name"] for d in data], names)
        res = self.client.get(f"{STORE}designs/?kind=honeycomb&style=neon")
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["style"]))

    def test_roles(self):
        design = self.make()
        self.client.force_authenticate(make_user("maker", role="Production Manager"))
        self.assertEqual(self.client.get(DESIGNS).status_code, 200)
        self.assertEqual(self.client.patch(f"{DESIGNS}{design.pk}/", {"name": "Lily"}, format="json").status_code, 200)
        self.client.force_authenticate(make_user("packer", role="Packing"))
        self.assertEqual(self.client.get(DESIGNS).status_code, 403)
        self.assertEqual(self.client.post(DESIGNS, {"name": "X"}, format="json").status_code, 403)
        self.assertEqual(self.client.delete(f"{DESIGNS}{design.pk}/").status_code, 403)

    def test_the_list_follows_the_store_position(self):
        for name, sort in (("Aster", 0), ("Bloom", 2), ("Clove", 1)):
            self.make(name=name)
            HoneycombDesign.objects.filter(name=name).update(sort=sort)
        names = [d["name"] for d in self.client.get(DESIGNS).data["results"]]
        self.assertEqual(names, ["Clove", "Bloom", "Aster"])


class DesignStoreTests(DesignFixture):
    def test_the_store_lists_designs_on_sale_with_their_frames_and_no_keys(self):
        design = self.on_sale()
        hidden = self.upload_art(self.make(name="Hidden"))
        HoneycombDesignPrice.objects.filter(design=design, frame=self.small).update(price_override=Decimal("1499"))
        self.client.force_authenticate(None)
        data = self.client.get(f"{STORE}designs/?kind=honeycomb").data
        self.assertEqual([d["name"] for d in data], ["Lotus"])
        self.assertNotIn(hidden.name, [d["name"] for d in data])
        lotus = data[0]
        self.assertEqual((lotus["kind"], lotus["orient"]), ("honeycomb", "portrait"))
        self.assertTrue(lotus["image_url"])
        self.assertEqual([f["frame"]["name"] for f in lotus["frames"]], ["Small", "Large"])
        self.assertEqual(lotus["frames"][0]["price"], "1499.00")
        self.assertNotIn("key", str(lotus))
        # a frame taken off sale leaves the list
        FrameSize.objects.filter(pk=self.small.pk).update(active=False)
        data = self.client.get(f"{STORE}designs/?kind=honeycomb").data
        self.assertEqual([f["frame"]["name"] for f in data[0]["frames"]], ["Large"])
        # the lithophane list is unchanged without kind
        self.assertEqual(self.client.get(f"{STORE}designs/").data, [])

    def test_a_customer_orders_a_design_in_a_frame_with_no_upload(self):
        design = self.on_sale()
        HoneycombDesignPrice.objects.filter(design=design, frame=self.large).update(price_override=Decimal("2999"))
        self.client.force_authenticate(None)
        res = self.client.post(f"{STORE}honeycomb/quotes/", {"design": design.pk, "frame": self.large.pk,
                                                            "turnstile_token": "test-pass"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual((res.data["status"], res.data["final_price"], res.data["needs_acceptance"]),
                         ("priced", "2999.00", False))
        quote = HoneycombQuote.objects.get(token=res.data["token"])
        source = HoneycombDesignPrice.objects.get(design=design, frame=self.large).quote
        self.assertFalse(quote.is_test)
        self.assertEqual((quote.frame, quote.settings, quote.frame_spec), (self.large, source.settings,
                                                                            source.frame_spec))
        # the steps it was priced with go with it, beside the Owner's own price it sells at (#334)
        self.assertTrue(source.price_steps)
        self.assertEqual(quote.price_steps, source.price_steps)
        folder = f"store/honeycomb/{quote.token}/"
        for key in (quote.photo_key, quote.prepared_key, quote.stl_zip_key, quote.client_preview_key,
                    *quote.sliced_keys.values()):
            self.assertTrue(key.startswith(folder) and storage.exists(key), key)
        self.assertEqual(storage.read_bytes(quote.client_preview_key), PREVIEW)
        self.assertEqual(sorted(quote.sliced_keys), sorted(source.sliced_keys))
        # it goes through checkout like a photo quote
        from apps.core.models import Setting
        from apps.sales.models import OrderItem

        Setting.objects.update_or_create(key="store_payment_mode", defaults={"value": "offline"})
        body = {"quote": str(quote.token), "name": "Anu Thomas", "phone": "9847012345", "email": "anu@example.com",
                "photo_consent": True, "turnstile_token": "test-pass",
                "address": {"line1": "12 MG Road", "line2": "", "city": "Kochi", "state": "Kerala", "pin": "682011"}}
        self.client.force_authenticate(None)
        sign_in(self.client)  # ordering needs a signed-in account (#337)
        with mock.patch("apps.store.tasks.send_order_received.delay"), self.captureOnCommitCallbacks(execute=True):
            order = self.client.post(f"{STORE}orders/", body, format="json")
        self.assertEqual(order.status_code, 201, order.data)
        item = OrderItem.objects.get(honeycomb_quote=quote)
        self.assertEqual(item.product, self.large.product)

    def test_checkout_refuses_a_design_taken_off_sale_meanwhile(self):
        design = self.on_sale()
        self.client.force_authenticate(None)
        res = self.client.post(f"{STORE}honeycomb/quotes/", {"design": design.pk, "frame": self.small.pk,
                                                            "turnstile_token": "test-pass"}, format="json")
        quote = HoneycombQuote.objects.get(token=res.data["token"])
        self.assertEqual(quote.sold_design, design)
        HoneycombDesign.objects.filter(pk=design.pk).update(published=False, featured=False)
        from apps.core.models import Setting

        Setting.objects.update_or_create(key="store_payment_mode", defaults={"value": "offline"})
        body = {"quote": str(quote.token), "name": "Anu Thomas", "phone": "9847012345", "email": "anu@example.com",
                "photo_consent": True, "turnstile_token": "test-pass",
                "address": {"line1": "12 MG Road", "line2": "", "city": "Kochi", "state": "Kerala", "pin": "682011"}}
        self.client.force_authenticate(None)
        sign_in(self.client)  # ordering needs a signed-in account (#337)
        res = self.client.post(f"{STORE}orders/", body, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "design_unavailable"))

    def test_files_gone_mid_copy_answer_design_unavailable(self):
        design = self.on_sale()
        self.client.force_authenticate(None)
        with mock.patch.object(storage, "read_bytes", side_effect=FileNotFoundError("gone")):
            res = self.client.post(f"{STORE}honeycomb/quotes/", {"design": design.pk, "frame": self.small.pk,
                                                                "turnstile_token": "test-pass"}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "design_unavailable"))

    def test_not_on_sale_answers_404(self):
        design = self.upload_art(self.make())  # priced, not published
        self.client.force_authenticate(None)
        body = {"design": design.pk, "frame": self.small.pk, "turnstile_token": "test-pass"}
        self.assertEqual(self.client.post(f"{STORE}honeycomb/quotes/", body, format="json").status_code, 404)
        HoneycombDesign.objects.filter(pk=design.pk).update(published=True)
        body["frame"] = FrameSize.objects.exclude(pk__in=[self.small.pk, self.large.pk]).first().pk
        self.assertEqual(self.client.post(f"{STORE}honeycomb/quotes/", body, format="json").status_code, 404)
