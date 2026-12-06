"""Recording a payment taken outside the app (#234): POST /orders/{id}/record-payment/, the shared confirm step,
and the unpaid window per payment mode."""
import datetime
import tempfile
from unittest import mock

from django.test import override_settings
from django.utils import timezone

from apps.core import storage
from apps.core.models import AuditLog, Setting
from apps.core.tests.factories import make_user
from apps.fulfilment.models import LithophaneUnit
from apps.sales.models import SalesOrder
from apps.store import services as store

from .test_orders import OrderFixture


class OfflineOrderFixture(OrderFixture):
    """A website order placed for offline payment: no Razorpay order, mode offline."""

    payment_mode = "offline"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()  # confirming copies the quote's photo to the unit
        self.addCleanup(tmp.cleanup)
        override = override_settings(MEDIA_ROOT=tmp.name, AWS_STORAGE_BUCKET="")
        override.enable()
        self.addCleanup(override.disable)
        super().setUp()
        storage.put_bytes(self.quote.photo_key, b"photo")
        placed = self.order().data
        self.sales_order = SalesOrder.objects.get(order_no=placed["order_no"])
        assert (self.sales_order.payment_mode, self.sales_order.payment_ref) == ("offline", "")
        self.owner = make_user("owner", "Owner")
        self.client.force_authenticate(self.owner)

    def record(self, body=None, order=None):
        order = order or self.sales_order
        url = f"/api/v1/orders/{order.pk}/record-payment/"
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(url, body or {"method": "upi", "reference": "UPI 4321"}, format="json")


@mock.patch("apps.store.tasks.send_order_confirmation.delay")
class RecordPaymentTests(OfflineOrderFixture):
    def test_paid_confirmed_and_units_made(self, send):
        res = self.record({"method": "upi", "reference": " 412398765432 ", "paid_at": "2026-12-01T10:00:00+05:30"})
        self.assertEqual(res.status_code, 200, res.data)
        order = SalesOrder.objects.get(pk=self.sales_order.pk)
        self.assertEqual((order.payment_status, order.status, order.payment_method, order.payment_id),
                         ("paid", "in_production", "upi", "manual:412398765432"))  # confirmed, units approved
        self.assertEqual(order.paid_at, datetime.datetime(2026, 12, 1, 4, 30, tzinfo=datetime.UTC))
        self.assertEqual(LithophaneUnit.objects.filter(order_item__order=order).count(), 1)
        send.assert_called_once_with(order.pk)
        row = AuditLog.objects.filter(table_name="sales_salesorder", row_id=str(order.pk),
                                      after_json__payment_method="upi").get()
        self.assertEqual((row.actor, row.after_json["payment_status"]), (self.owner, "paid"))
        self.assertEqual((res.data["payment_method"], res.data["payment_mode"]), ("upi", "offline"))
        self.assertEqual(res.data["payment_result"], "confirmed")

    def test_the_longest_reference_is_kept_whole(self, send):
        self.assertEqual(self.record({"method": "bank", "reference": "R" * 57}).status_code, 200)
        self.assertEqual(SalesOrder.objects.get(pk=self.sales_order.pk).payment_id, "manual:" + "R" * 57)

    def test_cash_needs_no_reference_and_defaults_to_now(self, send):
        res = self.record({"method": "cash"})
        self.assertEqual(res.status_code, 200, res.data)
        order = SalesOrder.objects.get(pk=self.sales_order.pk)
        self.assertEqual(order.payment_id, "manual:cash")
        self.assertLess(abs((timezone.now() - order.paid_at).total_seconds()), 60)

    def test_bad_details_refused_and_nothing_changes(self, send):
        future = (timezone.now() + datetime.timedelta(days=1)).isoformat()
        typo = (timezone.now() - datetime.timedelta(days=3650)).isoformat()
        for body, field in (({"method": "card", "reference": "x"}, "method"),
                            ({"method": "upi", "reference": ""}, "reference"),
                            ({"method": "bank", "reference": "x" * 58}, "reference"),
                            ({"method": "upi", "reference": "r", "paid_at": future}, "paid_at"),
                            ({"method": "upi", "reference": "r", "paid_at": typo}, "paid_at")):
            res = self.record(body)
            self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "validation_error"), body)
            self.assertIn(field, res.data["error"]["fields"], body)
        self.assertEqual(SalesOrder.objects.get(pk=self.sales_order.pk).payment_status, "pending")
        send.assert_not_called()

    def test_refusals(self, send):
        self.assertEqual(self.record().status_code, 200)
        res = self.record()  # a second recording
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "not_pending"))

        online = self.sales_order
        SalesOrder.objects.filter(pk=online.pk).update(payment_status="pending", payment_ref="order_FAKE1")
        res = self.record()
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "paid_online"))

        SalesOrder.objects.filter(pk=online.pk).update(payment_ref="", status="cancelled")
        res = self.record()
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "order_cancelled"))

    def test_confirm_failure_keeps_the_payment(self, send):
        with mock.patch("apps.sales.services.confirm_order", side_effect=RuntimeError("boom")), \
                self.assertLogs("apps.core.alerts", "ERROR"):
            res = self.record()
        self.assertEqual((res.status_code, res.data["payment_result"]), (200, "paid_not_confirmed"))
        order = SalesOrder.objects.get(pk=self.sales_order.pk)
        self.assertEqual((order.payment_status, order.status), ("paid", "new"))

    def test_roles(self, send):
        for role, allowed in (("Support", True), ("Production", False), ("Packing", False)):
            self.client.force_authenticate(make_user(role.lower(), role))
            res = self.client.post(f"/api/v1/orders/{self.sales_order.pk}/record-payment/",
                                   {"method": "nope"}, format="json")
            self.assertEqual(res.status_code, 400 if allowed else 403, role)
        # a custom group that may record payments but not confirm orders: refused for a new order
        from django.contrib.auth.models import Group, Permission

        clerk = make_user("clerk", "Support")
        group = Group.objects.create(name="Payments clerk")
        group.permissions.add(Permission.objects.get(codename="record_payment_salesorder"))
        clerk.groups.set([group])
        self.client.force_authenticate(clerk)
        res = self.client.post(f"/api/v1/orders/{self.sales_order.pk}/record-payment/",
                               {"method": "cash"}, format="json")
        self.assertEqual(res.status_code, 403)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.post(f"/api/v1/orders/{self.sales_order.pk}/record-payment/", {}).status_code,
                         401)


class ChoicesTests(OfflineOrderFixture):
    def test_constraints_match_the_choices(self):
        from apps.sales.services import MANUAL_METHODS

        checks = {c.name: c.condition.children[0][1] for c in SalesOrder._meta.constraints
                  if c.name in ("order_payment_method_valid", "order_payment_mode_valid")}
        self.assertEqual(sorted(checks["order_payment_method_valid"]), sorted(SalesOrder.Method.values))
        self.assertEqual(sorted(checks["order_payment_mode_valid"]), sorted(SalesOrder.Mode.values))
        self.assertTrue(set(MANUAL_METHODS) < set(SalesOrder.Method.values))


class UnpaidWindowTests(OfflineOrderFixture):
    def age(self, order, **delta):
        SalesOrder.objects.filter(pk=order.pk).update(placed_at=timezone.now() - datetime.timedelta(**delta))

    def test_offline_orders_wait_for_the_offline_window(self):
        self.age(self.sales_order, days=2)
        self.assertEqual(store.cancel_unpaid_store_orders()["cancelled"], 0)
        self.age(self.sales_order, days=7, minutes=1)
        self.assertEqual(store.cancel_unpaid_store_orders()["cancelled"], 1)
        self.assertEqual(SalesOrder.objects.get(pk=self.sales_order.pk).status, "cancelled")

    def test_zero_never_cancels_offline_orders(self):
        Setting.objects.create(key="store_offline_unpaid_days", value="0")
        self.age(self.sales_order, days=60)
        self.assertEqual(store.cancel_unpaid_store_orders()["cancelled"], 0)

    def test_orders_placed_before_payment_modes_keep_24_hours(self):
        SalesOrder.objects.filter(pk=self.sales_order.pk).update(payment_mode="")
        self.age(self.sales_order, hours=23)
        self.assertEqual(store.cancel_unpaid_store_orders()["cancelled"], 0)
        self.age(self.sales_order, hours=25)
        self.assertEqual(store.cancel_unpaid_store_orders()["cancelled"], 1)

    def test_online_orders_keep_24_hours(self):
        SalesOrder.objects.filter(pk=self.sales_order.pk).update(payment_mode="razorpay", payment_ref="order_FAKE9")
        self.age(self.sales_order, hours=25)
        self.assertEqual(store.cancel_unpaid_store_orders()["cancelled"], 1)
