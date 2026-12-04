"""Offline checkout (#235): with store_payment_mode offline an order is placed without Razorpay, says how to pay,
and emails the customer; an order keeps the mode it was placed with."""
from unittest import mock

from django.core import mail
from django.test import override_settings

from apps.core.models import Setting
from apps.sales.models import SalesOrder

from .test_orders import OrderFixture


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                   STORE_PUBLIC_URL="https://store.example.com", DEFAULT_FROM_EMAIL="orders@example.com")
class OfflineCheckoutTests(OrderFixture):
    payment_mode = "offline"

    def setUp(self):
        super().setUp()
        Setting.objects.create(key="store_contact_whatsapp", value="919876543210")
        Setting.objects.create(key="store_contact_instagram", value="mrstmakes")

    def place(self, **over):
        with self.captureOnCommitCallbacks(execute=True):
            return self.order(**over)

    def test_placed_without_razorpay_and_says_how_to_pay(self):
        with mock.patch("apps.sales.payments.create_payment_order") as gateway:
            res = self.place()
        self.assertEqual(res.status_code, 201, res.data)
        gateway.assert_not_called()
        order = SalesOrder.objects.get(order_no=res.data["order_no"])
        self.assertEqual((order.payment_mode, order.payment_ref, order.payment_status, order.status),
                         ("offline", "", "pending", "new"))
        self.assertEqual((res.data["payment_mode"], res.data["razorpay_order_id"], res.data["key_id"]),
                         ("offline", "", ""))
        self.assertEqual(res.data["contact"], {"whatsapp": "919876543210", "instagram": "mrstmakes"})

    def test_order_received_email_once(self):
        res = self.place()
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertIn("how to pay", message.subject)
        for body in (message.body, message.alternatives[0][0]):
            self.assertIn(res.data["order_no"], body)
            self.assertIn("349.00", body)
            self.assertIn("https://wa.me/919876543210", body)
            self.assertIn("https://instagram.com/mrstmakes", body)
            self.assertIn("7 days", body)
            self.assertIn(f"https://store.example.com/orders/{res.data['public_token']}", body)
        self.assertEqual(self.place().status_code, 200)  # placing it again: the same order, no second email
        self.assertEqual(len(mail.outbox), 1)

    def test_no_received_email_once_paid(self):
        from apps.store import services

        res = self.place()
        order = SalesOrder.objects.get(order_no=res.data["order_no"])
        SalesOrder.objects.filter(pk=order.pk).update(payment_status="paid")
        self.assertEqual(services.send_order_email(order.pk, "received"), "skipped")

    def test_status_page_tells_how_to_pay_while_unpaid(self):
        res = self.place()
        status = self.client.get(f"/api/v1/store/orders/{res.data['public_token']}/").json()
        self.assertEqual((status["payment_mode"], status["unpaid_days"]), ("offline", 7))
        self.assertEqual(status["contact"], {"whatsapp": "919876543210", "instagram": "mrstmakes"})
        SalesOrder.objects.filter(order_no=res.data["order_no"]).update(payment_status="paid")
        status = self.client.get(f"/api/v1/store/orders/{res.data['public_token']}/").json()
        self.assertEqual((status["payment_mode"], status["contact"], status["unpaid_days"]), ("offline", None, None))

    def test_an_order_keeps_its_mode_after_a_switch(self):
        res = self.place()
        Setting.objects.filter(key="store_payment_mode").update(value="razorpay")
        with mock.patch("apps.sales.payments.create_payment_order") as gateway:
            again = self.place()
        self.assertEqual((again.status_code, again.data["payment_mode"]), (200, "offline"))
        gateway.assert_not_called()
        self.assertEqual(again.data["order_no"], res.data["order_no"])

    def test_an_online_order_razorpay_never_opened_becomes_offline_after_a_switch(self):
        from apps.core.exceptions import DomainError

        Setting.objects.filter(key="store_payment_mode").update(value="razorpay")
        down = DomainError("payment_unavailable", "down", status_code=502)
        with mock.patch("apps.sales.payments.create_payment_order", side_effect=down):
            self.assertEqual(self.place().status_code, 502)
        order = SalesOrder.objects.get()
        self.assertEqual((order.payment_mode, order.payment_ref), ("razorpay", ""))
        # still online: placing again tries Razorpay again
        with mock.patch("apps.sales.payments.create_payment_order", side_effect=down) as gateway:
            self.assertEqual(self.place().status_code, 502)
        gateway.assert_called_once()
        # the shop switched to offline: the stuck order is now paid by hand
        Setting.objects.filter(key="store_payment_mode").update(value="offline")
        with mock.patch("apps.sales.payments.create_payment_order") as gateway:
            res = self.place()
        gateway.assert_not_called()
        self.assertEqual((res.status_code, res.data["payment_mode"], res.data["razorpay_order_id"]),
                         (200, "offline", ""))
        self.assertEqual(SalesOrder.objects.get().payment_mode, "offline")
        self.assertEqual(len(mail.outbox), 1)  # told how to pay

    def test_received_email_failure_alerts_and_never_breaks_the_order(self):
        with mock.patch("django.core.mail.EmailMultiAlternatives.send", side_effect=OSError("smtp down")),                 self.assertLogs("apps.core.alerts", "ERROR") as logs:
            res = self.place()
        self.assertEqual(res.status_code, 201)
        self.assertIn("order-received email", logs.output[0])
        from apps.store import services

        order = SalesOrder.objects.get()
        with mock.patch("apps.store.tasks.send_order_received.delay", side_effect=RuntimeError("no broker")),                 self.assertLogs("apps.core.alerts", "ERROR") as logs:
            services._queue_order_received(order.pk)  # a broker that is down only alerts
        self.assertIn("could not be queued", logs.output[0])

    def test_an_online_order_keeps_razorpay_after_a_switch_to_offline(self):
        Setting.objects.filter(key="store_payment_mode").update(value="razorpay")
        res = self.place()
        self.assertEqual(res.data["payment_mode"], "razorpay")
        self.assertTrue(res.data["razorpay_order_id"])
        self.assertEqual(len(mail.outbox), 0)  # no order-received email for an online order
        Setting.objects.filter(key="store_payment_mode").update(value="offline")
        again = self.place()
        self.assertEqual((again.data["payment_mode"], again.data["razorpay_order_id"]),
                         ("razorpay", res.data["razorpay_order_id"]))
