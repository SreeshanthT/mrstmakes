"""Staff work on honeycomb units: files, status, rebuild, photo retention (docs/06 "/honeycomb/units/"; #250)."""
import io
import logging
import zipfile
from datetime import timedelta
from unittest import mock

from django.core.management import call_command
from django.utils import timezone

from apps.core import storage
from apps.core.models import AuditLog
from apps.core.tests.factories import make_user
from apps.fulfilment import services as fulfilment
from apps.fulfilment.models import Shipment
from apps.honeycomb import services
from apps.honeycomb.models import FrameSize, HoneycombUnit
from apps.honeycomb.tests.test_checkout import CheckoutFixture
from apps.sales import services as sales
from apps.sales.models import SalesOrder

URL = "/api/v1/honeycomb/units/"


@mock.patch("apps.store.tasks.send_order_received.delay")
@mock.patch("apps.store.tasks.send_order_confirmation.delay")
class UnitFixture(CheckoutFixture):
    def setUp(self):
        super().setUp()
        with self.captureOnCommitCallbacks(execute=True):
            placed = self.client.post("/api/v1/store/orders/", self.body(), format="json").data
        self.sales_order = SalesOrder.objects.get(order_no=placed["order_no"])
        self.owner = make_user()
        with self.captureOnCommitCallbacks(execute=True):
            sales.record_manual_payment(actor=self.owner, order_id=self.sales_order.pk, method="cash")
        self.unit = HoneycombUnit.objects.get()
        self.client.force_authenticate(self.owner)

    def move(self, status):
        return self.client.post(f"{URL}{self.unit.pk}/status/", {"status": status}, format="json")


class ListAndDetailTests(UnitFixture):
    def test_list_and_detail_with_links_and_never_keys(self, *_):
        rows = self.client.get(URL).data["results"]
        self.assertEqual([(r["unit_code"], r["status"], r["order"]["order_no"]) for r in rows],
                         [(self.unit.unit_code, "built", self.sales_order.order_no)])
        self.assertEqual(rows[0]["frame"]["shape"], "rect")
        self.assertIn("token=", rows[0]["thumb_url"])
        detail = self.client.get(f"{URL}{self.unit.pk}/").data
        files = detail["files"]
        self.assertTrue(all("token=" in files[k] for k in ("photo", "prepared", "client_preview", "zip")))
        self.assertIsNone(files["final_preview"])
        self.assertEqual(len(files["sliced"]), 3)
        self.assertFalse([k for k in (*detail, *rows[0]) if k.endswith("_key") or k == "sliced_keys"])
        self.assertEqual(detail["settings"], {"detail": 3})
        self.assertEqual(self.client.get(URL, {"status": "printing"}).data["results"], [])
        self.assertEqual(len(self.client.get(URL, {"order": self.sales_order.pk}).data["results"]), 1)
        self.assertEqual(self.client.get(URL, {"order": self.sales_order.pk + 1}).data["results"], [])
        HoneycombUnit.objects.filter(pk=self.unit.pk).update(client_preview_key="")
        self.assertIsNone(self.client.get(URL).data["results"][0]["thumb_url"])


class StatusTests(UnitFixture):
    def test_built_printing_done_makes_the_order_ready(self, *_):
        self.assertEqual(SalesOrder.objects.get(pk=self.sales_order.pk).status, "in_production")
        self.assertEqual(self.move("printing").data["status"], "printing")
        self.assertEqual(self.move("done").data["status"], "done")
        self.assertEqual(SalesOrder.objects.get(pk=self.sales_order.pk).status, "ready")
        self.assertEqual(AuditLog.objects.filter(table_name="honeycomb_honeycombunit", action="update").count(), 2)

    def test_the_order_waits_for_every_piece_of_the_item(self, *_):
        second = HoneycombUnit.objects.create(order_item=self.unit.order_item, unit_code="HC-0002", status="built",
                                              frame_spec=self.unit.frame_spec, settings=self.unit.settings)
        type(self.unit.order_item).objects.filter(pk=self.unit.order_item_id).update(qty=2)
        self.move("printing")
        self.move("done")
        self.assertEqual(SalesOrder.objects.get(pk=self.sales_order.pk).status, "in_production")
        for status in ("printing", "done"):
            self.client.post(f"{URL}{second.pk}/status/", {"status": status}, format="json")
        self.assertEqual(SalesOrder.objects.get(pk=self.sales_order.pk).status, "ready")

    def test_steps_out_of_order_are_refused(self, *_):
        res = self.move("done")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "wrong_status"))
        self.move("printing")
        self.assertEqual(self.move("built").data["status"], "built")  # undo a mistake
        self.assertEqual(self.client.post(f"{URL}{self.unit.pk}/status/", {"status": "cancelled"},
                                          format="json").status_code, 400)


class RebuildTests(UnitFixture):
    def test_rebuild_makes_a_zip_a_preview_and_stats_and_drops_the_old_slices(self, *_):
        small = FrameSize.objects.get(name="Small", shape="rect", style="honeycomb")
        old_sliced = [*self.unit.sliced_keys.values(), self.unit.stl_zip_key]
        HoneycombUnit.objects.filter(pk=self.unit.pk).update(status="awaiting_build")
        storage.put_bytes(self.unit.prepared_key, services.REFERENCE.read_bytes(), "image/png")
        HoneycombUnit.objects.filter(pk=self.unit.pk).update(frame_spec=small.spec())
        with self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(f"{URL}{self.unit.pk}/rebuild/")
        self.assertEqual(res.status_code, 202, res.data)
        unit = HoneycombUnit.objects.get(pk=self.unit.pk)
        self.assertEqual((unit.status, unit.sliced_keys, unit.slice_profiles), ("built", {}, {}))
        self.assertNotIn(unit.stl_zip_key, old_sliced)
        with zipfile.ZipFile(io.BytesIO(storage.read_bytes(unit.stl_zip_key))) as z:
            # the piece and its desk stand (#326)
            self.assertTrue(any(n.endswith("_stand.stl") for n in z.namelist()))
            self.assertEqual(len([n for n in z.namelist() if n.endswith(".stl")]), 2)
        self.assertTrue(storage.read_bytes(unit.final_preview_key).startswith(b"\x89PNG"))
        self.assertEqual(unit.build_stats["keyholes"], 0)  # a desk piece: no keyholes
        self.assertEqual(len(unit.build_stats["stand_mm"]), 2)
        self.assertIn("built_at", unit.build_stats)
        self.assertFalse(any(storage.exists(k) for k in old_sliced))

    def test_a_failed_build_keeps_the_unit_and_says_why(self, *_):
        with self.assertLogs("apps.core.alerts", logging.ERROR), self.captureOnCommitCallbacks(execute=True):
            self.client.post(f"{URL}{self.unit.pk}/rebuild/")  # its prepared image is not a real PNG here
        unit = HoneycombUnit.objects.get(pk=self.unit.pk)
        self.assertEqual((unit.status, unit.stl_zip_key), ("built", self.unit.stl_zip_key))
        self.assertIn("error", unit.build_stats)
        self.assertIn("failed_at", unit.build_stats)
        self.assertTrue(storage.exists(unit.stl_zip_key))

    def test_a_build_that_finds_the_unit_printing_changes_nothing_and_leaves_no_files(self, *_):
        storage.put_bytes(self.unit.prepared_key, services.REFERENCE.read_bytes(), "image/png")
        small = FrameSize.objects.get(name="Small", shape="rect", style="honeycomb")
        HoneycombUnit.objects.filter(pk=self.unit.pk).update(frame_spec=small.spec(), status="printing")
        with mock.patch.object(storage, "put_bytes", wraps=storage.put_bytes) as put,                 self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(services.run_build_unit(self.unit.pk), "skipped")
        unit = HoneycombUnit.objects.get(pk=self.unit.pk)
        self.assertEqual((unit.stl_zip_key, unit.sliced_keys), (self.unit.stl_zip_key, self.unit.sliced_keys))
        self.assertTrue(storage.exists(unit.stl_zip_key))
        self.assertFalse(any(storage.exists(c.args[0]) for c in put.call_args_list))

    def test_no_rebuild_once_printing_or_after_the_photo_is_gone(self, *_):
        self.move("printing")
        self.assertEqual(self.client.post(f"{URL}{self.unit.pk}/rebuild/").status_code, 409)
        self.move("built")
        HoneycombUnit.objects.filter(pk=self.unit.pk).update(prepared_key="")
        res = self.client.post(f"{URL}{self.unit.pk}/rebuild/")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "no_prepared_image"))
        HoneycombUnit.objects.filter(pk=self.unit.pk).update(photo_deleted_at=self.unit.created_at)
        res = self.client.post(f"{URL}{self.unit.pk}/rebuild/")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "photo_deleted"))


class PurgeTests(UnitFixture):
    def test_a_unit_of_an_order_still_in_production_is_kept(self, *_):
        self.assertEqual(services.purge_unit_photos(), {"purged": 0, "failed": 0})
        self.assertTrue(storage.exists(HoneycombUnit.objects.get().photo_key))

    def test_a_delivered_orders_unit_is_purged_once_the_return_window_is_over(self, *_):
        delivered = timezone.now() - timedelta(days=3)
        Shipment.objects.create(order=self.sales_order, awb="HC-DEL-1", status="delivered", delivered_at=delivered)
        SalesOrder.objects.filter(pk=self.sales_order.pk).update(status="delivered")
        window = fulfilment._retention_window()
        self.assertEqual(services.purge_unit_photos(now=delivered + window - timedelta(minutes=1))["purged"], 0)
        self.assertEqual(services.purge_unit_photos(now=delivered + window)["purged"], 1)
        self.assertFalse(storage.exists(self.unit.photo_key))
        self.assertEqual(AuditLog.objects.filter(table_name="honeycomb_unit_files", action="delete").count(), 1)

    def test_a_cancelled_orders_unit_loses_every_file(self, *_):
        sales.cancel_order(actor=None, order_id=self.sales_order.pk)
        keys = [self.unit.photo_key, self.unit.stl_zip_key, *self.unit.sliced_keys.values()]
        self.assertEqual(services.purge_unit_photos(), {"purged": 1, "failed": 0})
        unit = HoneycombUnit.objects.get()
        self.assertIsNotNone(unit.photo_deleted_at)
        self.assertEqual((unit.photo_key, unit.stl_zip_key, unit.sliced_keys), ("", "", {}))
        self.assertFalse(any(storage.exists(k) for k in keys))
        call_command("purge_honeycomb_photos", stdout=io.StringIO())  # nothing left; runs clean


class PermissionTests(UnitFixture):
    def test_production_works_units_packing_reads_support_none(self, *_):
        self.client.force_authenticate(make_user("pm", "Production Manager"))
        self.assertEqual(self.move("printing").status_code, 200)
        self.client.force_authenticate(make_user("packer", "Packing"))
        self.assertEqual(self.client.get(URL).status_code, 200)
        self.assertEqual(self.move("done").status_code, 403)
        self.client.force_authenticate(make_user("support", "Support"))
        self.assertEqual(self.client.get(URL).status_code, 403)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(URL).status_code, 401)
