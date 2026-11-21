from datetime import timedelta
from io import StringIO
from unittest import mock

from django.conf import settings
from django.core.management import call_command
from django.utils import timezone

from apps.core import storage
from apps.core.models import AuditLog
from apps.fulfilment import services as fulfilment
from apps.fulfilment.models import LithophaneUnit
from apps.sales import services as sales
from apps.sales.models import SalesOrder

from .test_lithophane_ship import ShipLithophaneTests


class PhotoPurgeTests(ShipLithophaneTests):
    """Reuses the confirm-to-ship fixture; the inherited end-to-end tests run here too."""

    def shipped_unit(self):
        order = self.order((self.litho, 1))
        unit = LithophaneUnit.objects.filter(order_item__order=order).get()
        self.approve(unit)
        self.print_and_pass([unit], "90")
        shipment = self.ship(order)
        unit.refresh_from_db()
        return order, unit, shipment

    def deliver(self, order, shipment, days_ago):
        when = timezone.now() - timedelta(days=days_ago)
        shipment.__class__.objects.filter(pk=shipment.pk).update(status="delivered", delivered_at=when)
        SalesOrder.objects.filter(pk=order.pk).update(status="delivered")

    def files_exist(self, unit, photo_key):
        return storage.exists(photo_key), bool(unit.preview_key) and storage.exists(unit.preview_key)

    def test_purged_after_the_window_kept_before(self):
        old_order, old_unit, old_ship = self.shipped_unit()
        new_order, new_unit, new_ship = self.shipped_unit()
        self.deliver(old_order, old_ship, days_ago=8)
        self.deliver(new_order, new_ship, days_ago=3)
        old_photo, old_preview = old_unit.photo_key, old_unit.preview_key

        self.assertEqual(fulfilment.purge_lithophane_photos(), {"purged": 1, "failed": 0})
        old_unit.refresh_from_db()
        new_unit.refresh_from_db()
        self.assertIsNotNone(old_unit.photo_deleted_at)
        self.assertEqual(old_unit.preview_key, "")
        self.assertFalse(storage.exists(old_photo) or storage.exists(old_preview))
        self.assertTrue(AuditLog.objects.filter(table_name="fulfilment_lithophaneunit", row_id=str(old_unit.pk),
                                                after_json__reason="retention").exists())
        self.assertIsNone(new_unit.photo_deleted_at)
        self.assertTrue(storage.exists(new_unit.photo_key) and storage.exists(new_unit.preview_key))

        self.assertEqual(fulfilment.purge_lithophane_photos(), {"purged": 0, "failed": 0})  # harmless again

    def test_cancelled_order_purged_at_once_and_open_orders_kept(self):
        order = self.order((self.litho, 1))
        unit = LithophaneUnit.objects.filter(order_item__order=order).get()
        self.approve(unit)
        open_order = self.order((self.litho, 1))
        open_unit = LithophaneUnit.objects.filter(order_item__order=open_order).get()
        self.approve(open_unit)
        sales.cancel_order(actor=self.owner, order_id=order.pk)
        self.assertEqual(fulfilment.purge_lithophane_photos()["purged"], 1)
        unit.refresh_from_db()
        open_unit.refresh_from_db()
        self.assertIsNotNone(unit.photo_deleted_at)
        self.assertIsNone(open_unit.photo_deleted_at)

    def test_rto_waits_one_window_after_the_return(self):
        order, unit, shipment = self.shipped_unit()
        fulfilment.return_shipment(actor=self.owner, shipment_id=shipment.pk, reason="refused")
        self.assertEqual(fulfilment.purge_lithophane_photos()["purged"], 0)
        later = timezone.now() + timedelta(days=8)
        self.assertEqual(fulfilment.purge_lithophane_photos(now=later)["purged"], 1)

    def test_detail_has_no_photo_link_after_purge(self):
        order, unit, shipment = self.shipped_unit()
        self.deliver(order, shipment, days_ago=30)
        fulfilment.purge_lithophane_photos()
        from apps.fulfilment.serializers import LithophaneUnitDetailSerializer

        unit.refresh_from_db()
        data = LithophaneUnitDetailSerializer(unit).data
        self.assertEqual((data["has_photo"], data["photo_url"], data["preview_url"]), (False, None, None))

    def test_storage_failure_alerts_and_does_not_stop_the_rest(self):
        a = self.shipped_unit()
        b = self.shipped_unit()
        for order, _, shipment in (a, b):
            self.deliver(order, shipment, days_ago=10)
        real_delete = storage.delete

        def flaky(key):
            if key == a[1].photo_key:
                raise OSError("bucket unavailable")
            return real_delete(key)

        with mock.patch.object(storage, "delete", side_effect=flaky):
            with self.assertLogs("apps.core.alerts", level="ERROR") as logs:
                result = fulfilment.purge_lithophane_photos()
        self.assertEqual(result, {"purged": 1, "failed": 1})
        self.assertIn(a[1].unit_code, logs.output[0])
        a[1].refresh_from_db()
        self.assertIsNone(a[1].photo_deleted_at)  # retried next night
        self.assertEqual(fulfilment.purge_lithophane_photos()["purged"], 1)

    def test_command_task_and_schedule(self):
        from apps.fulfilment import tasks

        order, unit, shipment = self.shipped_unit()
        self.deliver(order, shipment, days_ago=10)
        out = StringIO()
        call_command("purge_lithophane_photos", stdout=out)
        self.assertIn("purged: 1", out.getvalue())
        self.assertEqual(tasks.purge_lithophane_photos.apply().get(), {"purged": 0, "failed": 0})
        self.assertEqual(settings.CELERY_BEAT_SCHEDULE["purge-lithophane-photos"]["task"],
                         "apps.fulfilment.tasks.purge_lithophane_photos")
