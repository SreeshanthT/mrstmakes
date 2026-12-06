"""Ready-made designs sliced and priced per size (docs/06 "POST /products/{id}/slice-design/"; #183)."""
import tempfile
from decimal import Decimal
from unittest import mock

from django.test import override_settings
from rest_framework.test import APITestCase

from apps.catalog import services as catalog
from apps.catalog.models import DesignSlice, Product
from apps.core import storage
from apps.core.models import Setting
from apps.core.tests.factories import make_printer, make_user
from apps.production.profiles import lithophane_profiles
from apps.production.slicer import SliceFailed, SliceResult
from apps.store.services import SAMPLE_PHOTO

URL = "/api/v1/products/{}/"


def sliced(grams=40.0, minutes=150):
    return SliceResult(minutes=minutes, grams=grams, layers=200, gcode_3mf=b"3mf bytes")


class DesignSliceFixture(APITestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = override_settings(MEDIA_ROOT=tmp.name, AWS_STORAGE_BUCKET="")
        override.enable()
        self.addCleanup(override.disable)
        printer = make_printer("A1-09", purchase_cost=Decimal("30000"), parts_budget=Decimal("6000"),
                               resale_value=Decimal("6000"), life_hours=5000)
        Setting.objects.update_or_create(key="store_pricing_printer", defaults={"value": str(printer.pk)})
        litho = Product.objects.create(sku="LITHO-A", name="Lithophane", category="lithophane", tracking_level="unit")
        self.small = catalog.create_size(actor=None, name="10 x 15 cm", width_mm=Decimal("100"),
                                         height_mm=Decimal("150"), product=litho, sort_order=1)
        self.large = catalog.create_size(actor=None, name="15 x 20 cm", width_mm=Decimal("150"),
                                         height_mm=Decimal("200"), product=litho, sort_order=2)
        self.retired = catalog.create_size(actor=None, name="Old", width_mm=Decimal("90"), height_mm=Decimal("90"),
                                           product=litho, active=False)
        self.design = Product.objects.create(sku="LITHO-STAR", name="Starry night", category="lithophane",
                                             tracking_level="unit", is_design=True,
                                             design_image_key="catalog/designs/1/art.jpg")
        storage.put_bytes(self.design.design_image_key, SAMPLE_PHOTO.read_bytes(), "image/jpeg")
        self.client.force_authenticate(make_user())  # Owner: sees costs

    def slice_all(self, result=None, **patch):
        with mock.patch("apps.production.slicer.slice_stl", return_value=result or sliced(), **patch) as slicer, \
                self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(URL.format(self.design.pk) + "slice-design/")
        return res, slicer


class SliceTests(DesignSliceFixture):
    def test_one_slice_per_active_size_with_its_price_and_file(self):
        res, slicer = self.slice_all()
        self.assertEqual(res.status_code, 202, res.data)
        self.assertEqual(slicer.call_count, 2)  # the retired size is left out
        rows = {r.size_id: r for r in DesignSlice.objects.all()}
        self.assertEqual(set(rows), {self.small.pk, self.large.pk})
        for row in rows.values():
            self.assertEqual((row.status, row.grams, row.minutes), ("ready", Decimal("40.00"), 150))
            self.assertGreater(row.suggested_price, 0)
            self.assertEqual(storage.read_bytes(row.sliced_3mf_key), b"3mf bytes")
            self.assertEqual(row.params["thickness"]["max_mm"], "3.00")
            self.assertEqual(row.slice_profiles, {kind: v.pk for kind, v in lithophane_profiles().items()})
        listed = self.client.get(URL.format(self.design.pk) + "design-slices/").data
        self.assertEqual([r["size"]["name"] for r in listed], ["10 x 15 cm", "15 x 20 cm"])
        self.assertEqual(listed[0]["price"], listed[0]["suggested_price"])
        self.assertTrue(listed[0]["sliced_3mf_url"])
        self.assertEqual((listed[0]["grams"], listed[0]["minutes"]), ("40.00", 150))
        self.assertNotIn("sliced_3mf_key", listed[0])

    def test_slicing_again_keeps_the_override(self):
        self.slice_all()
        row = DesignSlice.objects.get(size=self.small)
        res = self.client.patch(URL.format(self.design.pk) + "design-slices/",
                                {"slice": row.pk, "price_override": "499.00"}, format="json")
        self.assertEqual((res.status_code, res.data["price"]), (200, "499.00"))
        self.slice_all(sliced(grams=60.0, minutes=200))
        row.refresh_from_db()
        self.assertEqual((row.price_override, row.grams, row.status), (Decimal("499.00"), Decimal("60.00"), "ready"))
        res = self.client.patch(URL.format(self.design.pk) + "design-slices/",
                                {"slice": row.pk, "price_override": None}, format="json")
        self.assertEqual(res.data["price"], res.data["suggested_price"])

    def test_a_size_that_cannot_slice_keeps_the_reason(self):
        self.slice_all(side_effect=SliceFailed("Model too thin for the nozzle"))
        self.assertEqual(set(DesignSlice.objects.values_list("status", flat=True)), {"failed"})
        self.assertIn("too thin", DesignSlice.objects.first().failure_reason)

    def test_refusals(self):
        plain = Product.objects.create(sku="LITHO-P", name="P", category="lithophane", tracking_level="unit")
        res = self.client.post(URL.format(plain.pk) + "slice-design/")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "not_a_design"))
        Product.objects.filter(pk=self.design.pk).update(design_image_key="")
        res = self.client.post(URL.format(self.design.pk) + "slice-design/")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "design_image_missing"))

    def test_bad_prices_are_refused(self):
        self.slice_all()
        row = DesignSlice.objects.first()
        for bad in ("0", "-5", "abc"):
            with self.subTest(bad):
                res = self.client.patch(URL.format(self.design.pk) + "design-slices/",
                                        {"slice": row.pk, "price_override": bad}, format="json")
                self.assertEqual(res.status_code, 400)
        other = Product.objects.create(sku="LITHO-O", name="O", category="lithophane", tracking_level="unit",
                                       is_design=True)
        res = self.client.patch(URL.format(other.pk) + "design-slices/", {"slice": row.pk, "price_override": "10"},
                                format="json")
        self.assertEqual(res.status_code, 404)  # a slice of another design

    def test_costs_only_for_those_who_may_see_them(self):
        self.slice_all()
        self.client.force_authenticate(make_user("support", role="Support"))
        row = self.client.get(URL.format(self.design.pk) + "design-slices/").data[0]
        self.assertNotIn("grams", row)
        self.assertNotIn("minutes", row)
        self.assertIn("price", row)


class PublishTests(DesignSliceFixture):
    def test_a_design_needs_a_ready_slice_before_it_is_published(self):
        res = self.client.patch(URL.format(self.design.pk), {"store_published": True}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "design_not_sliced"))
        self.slice_all()
        res = self.client.patch(URL.format(self.design.pk), {"store_published": True}, format="json")
        self.assertEqual((res.status_code, res.data["store_published"]), (200, True))

    def test_a_slice_of_a_retired_size_does_not_count(self):
        self.slice_all()
        catalog.update_size(actor=None, size_id=self.small.pk, active=False)
        catalog.update_size(actor=None, size_id=self.large.pk, active=False)
        res = self.client.patch(URL.format(self.design.pk), {"store_published": True}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "design_not_sliced"))


class PermissionTests(DesignSliceFixture):
    def test_roles_without_product_changes_are_refused(self):
        self.slice_all()
        row = DesignSlice.objects.first()
        for role in ("Packing", "Support"):
            with self.subTest(role):
                self.client.force_authenticate(make_user(f"u-{role}", role=role))
                self.assertEqual(self.client.post(URL.format(self.design.pk) + "slice-design/").status_code, 403)
                res = self.client.patch(URL.format(self.design.pk) + "design-slices/",
                                        {"slice": row.pk, "price_override": "1"}, format="json")
                self.assertEqual(res.status_code, 403)
        row.refresh_from_db()
        self.assertIsNone(row.price_override)


class RaceAndRecoveryTests(DesignSliceFixture):
    def test_an_older_run_never_saves_over_a_newer_request(self):
        from apps.store import services as store
        self.slice_all()
        row = DesignSlice.objects.get(size=self.small)
        first_file = row.sliced_3mf_key
        with self.captureOnCommitCallbacks(execute=False):  # request 2 queued, its task not run yet
            catalog.start_design_slices(actor=None, product_id=self.design.pk)
        row.refresh_from_db()
        old_request = row.slice_request - 1
        with mock.patch("apps.production.slicer.slice_stl", return_value=sliced(grams=99.0)):
            self.assertEqual(store.run_design_slice(row.pk, old_request), "skipped")  # a late run of request 1
        row.refresh_from_db()
        self.assertEqual(row.status, "slicing")
        with mock.patch("apps.production.slicer.slice_stl", return_value=sliced(grams=55.0)), \
                self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(store.run_design_slice(row.pk, row.slice_request), "ready")
        row.refresh_from_db()
        self.assertEqual(row.grams, Decimal("55.00"))
        self.assertNotEqual(row.sliced_3mf_key, first_file)  # its own file
        self.assertFalse(storage.exists(first_file))  # the old one went after commit

    def test_a_run_dropped_for_a_newer_request_deletes_its_file(self):
        from apps.store import services as store
        with self.captureOnCommitCallbacks(execute=False):
            catalog.start_design_slices(actor=None, product_id=self.design.pk)
        row = DesignSlice.objects.get(size=self.small)
        request = row.slice_request

        def newer_request_meanwhile(stl, profiles):
            DesignSlice.objects.filter(pk=row.pk).update(slice_request=request + 1)
            return sliced()
        with mock.patch("apps.production.slicer.slice_stl", side_effect=newer_request_meanwhile):
            self.assertEqual(store.run_design_slice(row.pk, request), "skipped")
        self.assertFalse(storage.exists(f"catalog/designs/{self.design.pk}/slices/{self.small.pk}-{request}.gcode.3mf"))

    def test_new_artwork_slices_the_design_again(self):
        self.slice_all()
        storage.put_bytes("catalog/designs/1/new.jpg", SAMPLE_PHOTO.read_bytes(), "image/jpeg")
        Product.objects.filter(pk=self.design.pk).update(design_image_pending_key="catalog/designs/1/new.jpg")
        with mock.patch("apps.production.slicer.slice_stl", return_value=sliced(grams=70.0)), \
                self.captureOnCommitCallbacks(execute=True):
            catalog.confirm_design_image(actor=None, product_id=self.design.pk)
        for row in DesignSlice.objects.all():
            self.assertEqual((row.status, row.grams, row.params["image"]),
                             ("ready", Decimal("70.00"), "catalog/designs/1/new.jpg"))

    def test_a_stuck_slice_fails_on_read_with_an_alert(self):
        import datetime

        from django.utils import timezone
        with self.captureOnCommitCallbacks(execute=False):
            catalog.start_design_slices(actor=None, product_id=self.design.pk)
        DesignSlice.objects.filter(size=self.small).update(
            slice_started_at=timezone.now() - datetime.timedelta(hours=1))
        with self.assertLogs("apps.core.alerts", "ERROR") as logs:
            rows = self.client.get(URL.format(self.design.pk) + "design-slices/").data
        self.assertIn("Is the slicer worker running?", logs.output[0])
        by_size = {r["size"]["id"]: r for r in rows}
        self.assertEqual((by_size[self.small.pk]["status"], by_size[self.large.pk]["status"]), ("failed", "slicing"))

    def test_a_passing_storage_error_is_tried_once_more(self):
        with mock.patch("apps.production.slicer.slice_stl", side_effect=[OSError("storage hiccup"), sliced(),
                                                                         OSError("again"), sliced()]):
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(URL.format(self.design.pk) + "slice-design/")
        self.assertEqual(set(DesignSlice.objects.values_list("status", flat=True)), {"ready"})

    def test_the_price_is_the_quote_price_with_the_bill_of_materials(self):
        from apps.catalog import bom
        from apps.sales.services import quote_price
        stand = catalog.create_component(actor=None, name="Wooden stand", unit_cost=Decimal("150"))
        bom.add_line(actor=None, owner=self.small, component_id=stand.pk, qty=1)
        self.slice_all()
        row = DesignSlice.objects.get(size=self.small)
        self.assertEqual(row.suggested_price,
                         quote_price(grams=40.0, minutes=150, parts=self.small)["suggested_price"])
        self.assertEqual(quote_price(grams=40.0, minutes=150, parts=self.small)["components"], Decimal("150.00"))
        # a new cost re-prices the ready slices at once (#320); the Owner's own price stays
        DesignSlice.objects.filter(pk=row.pk).update(price_override=Decimal("999"))
        other = DesignSlice.objects.get(size=self.large)
        before = other.suggested_price
        catalog.update_component(actor=None, component_id=stand.pk, unit_cost=Decimal("400"))
        row.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual(row.suggested_price,
                         quote_price(grams=40.0, minutes=150, parts=self.small)["suggested_price"])
        self.assertGreater(row.suggested_price, quote_price(grams=40.0, minutes=150)["suggested_price"] + 300)
        self.assertEqual(row.price_override, Decimal("999"))
        self.assertEqual(row.price_steps["components"], "400.00")  # the steps follow the new price (#334)
        self.assertEqual(row.price_steps["suggested_price"], str(row.suggested_price))
        self.assertEqual(other.suggested_price, before)  # its size does not use the stand
        # a change to the list re-prices too
        bom.remove_line(actor=None, owner=self.small, line_id=bom.lines(self.small).get().pk)
        row.refresh_from_db()
        self.assertEqual(row.suggested_price, quote_price(grams=40.0, minutes=150)["suggested_price"])

    def test_a_list_change_through_the_api_prices_the_design_again(self):
        # the size API loads the list prefetched: the re-price must read it as changed, not that copy (#320)
        from apps.sales.services import quote_price
        self.slice_all()
        stand = catalog.create_component(actor=None, name="Wooden stand", unit_cost=Decimal("150"))
        url = f"/api/v1/lithophane-sizes/{self.small.pk}/bom/"
        res = self.client.post(url, {"component": stand.pk, "qty": "1"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        row = DesignSlice.objects.get(size=self.small)
        self.assertEqual(row.suggested_price,
                         quote_price(grams=40.0, minutes=150, parts=self.small)["suggested_price"])
        self.assertGreater(row.suggested_price, quote_price(grams=40.0, minutes=150)["suggested_price"] + 100)
        res = self.client.delete(f"{url}{res.data['lines'][0]['id']}/")
        self.assertEqual(res.status_code, 200)
        row.refresh_from_db()
        self.assertEqual(row.suggested_price, quote_price(grams=40.0, minutes=150)["suggested_price"])

    def test_a_cost_change_while_slicing_is_counted(self):
        # each slice prices twice: when it slices (here a stale price, as if the cost changed meanwhile) and again
        # under its lock as it is saved, which is the price kept (#320)
        from apps.sales import services as sales
        real, calls = sales.quote_price, []

        def stale_then_real(**kw):
            calls.append(kw)
            return {"suggested_price": Decimal("1.00")} if len(calls) % 2 else real(**kw)

        with mock.patch("apps.sales.services.quote_price", side_effect=stale_then_real):
            self.slice_all()
        for size in (self.small, self.large):
            row = DesignSlice.objects.get(size=size)
            self.assertEqual(row.suggested_price,
                             real(grams=40.0, minutes=150, parts=size)["suggested_price"])

    def test_no_active_size(self):
        for size in (self.small, self.large):
            catalog.update_size(actor=None, size_id=size.pk, active=False)
        res = self.client.post(URL.format(self.design.pk) + "slice-design/")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "no_active_sizes"))

    def test_raw_errors_only_for_those_who_can_act_on_them(self):
        self.slice_all(side_effect=SliceFailed("Model too thin; /tmp/msm-slice-x/model.stl"))
        owner = self.client.get(URL.format(self.design.pk) + "design-slices/").data[0]
        self.assertIn("too thin", owner["failure_reason"])
        self.client.force_authenticate(make_user("support2", role="Support"))
        support = self.client.get(URL.format(self.design.pk) + "design-slices/").data[0]
        self.assertEqual(support["failure_reason"], "Could not be sliced.")

    def test_a_published_design_stays_editable_while_sliced_again(self):
        self.slice_all()
        Product.objects.filter(pk=self.design.pk).update(store_published=True)
        with self.captureOnCommitCallbacks(execute=False):
            catalog.start_design_slices(actor=None, product_id=self.design.pk)  # every size back to slicing
        res = self.client.patch(URL.format(self.design.pk), {"name": "Starry night, blue"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
