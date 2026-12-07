"""Order confirmation email (docs/04 "Web lithophane order"; #178). Sent with Django's locmem backend."""
import smtplib
from unittest import mock

from django.core import mail
from django.test import override_settings

from apps.sales.models import Customer, SalesOrder
from apps.store import tasks

from .test_razorpay_hook import HookFixture, event


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                   STORE_PUBLIC_URL="https://store.example.com", DEFAULT_FROM_EMAIL="orders@example.com")
class ConfirmationEmailTests(HookFixture):
    def pay(self):
        return self.post(event("payment.captured", self.ref))  # runs the commit hooks: apply, then the email

    def test_one_email_after_payment(self):
        self.pay()
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        order = SalesOrder.objects.get(order_no=self.placed["order_no"])
        self.assertEqual((message.to, message.from_email), (["anu@example.com"], "orders@example.com"))
        self.assertIn(order.order_no, message.subject)
        link = f"https://store.example.com/orders/{order.public_token}"
        html = message.alternatives[0][0]
        for body in (message.body, html):
            self.assertIn(order.order_no, body)
            self.assertIn(link, body)
            self.assertIn("10 x 15 cm", body)
            self.assertIn("349.00", body)
            self.assertIn("delete", body)  # the photo-deletion notice
            self.assertIn("dispatch it in about", body)  # a piece from their own photo: the turnaround (#363)
            self.assertNotIn("ships within", body)
        self.assertEqual(message.alternatives[0][1], "text/html")

    def test_no_email_on_a_replay_or_another_event(self):
        self.pay()
        self.pay()  # the same event again: duplicate
        self.post(event("order.paid", self.ref), event_id="evt_2")
        self.assertEqual(len(mail.outbox), 1)

    def test_no_email_for_a_failed_payment_or_a_payment_after_cancel(self):
        self.post(event("payment.failed", self.ref), event_id="evt_f")
        SalesOrder.objects.filter(order_no=self.placed["order_no"]).update(status="cancelled")
        with self.assertLogs("apps.core.alerts", "ERROR"):
            self.pay()
        self.assertEqual(mail.outbox, [])

    def test_a_customer_without_email_gets_none(self):
        Customer.objects.update(email="")
        with self.assertLogs("apps.store.services", "WARNING"):
            self.pay()
        self.assertEqual(mail.outbox, [])

    def test_a_failure_without_a_broker_alerts_and_never_breaks_the_webhook(self):
        broken = mock.patch("django.core.mail.EmailMultiAlternatives.send",
                            side_effect=smtplib.SMTPServerDisconnected("gone"))
        with broken, self.assertLogs("apps.core.alerts", "ERROR") as logs:
            res = self.pay()  # eager Celery, as in development and tests: the real retry path
        self.assertEqual(res.status_code, 200)
        self.assertIn("could not be sent (SMTPServerDisconnected)", logs.output[0])
        from apps.core.models import SyncEvent
        self.assertEqual(SyncEvent.objects.get().status, "applied")
        self.assertEqual(SalesOrder.objects.get(order_no=self.placed["order_no"]).payment_status, "paid")

    def test_a_broker_that_is_down_only_alerts(self):
        with mock.patch.object(tasks.send_order_confirmation, "delay", side_effect=ConnectionError("no broker")), \
                self.assertLogs("apps.core.alerts", "ERROR") as logs:
            res = self.pay()
        self.assertEqual(res.status_code, 200)
        self.assertIn("could not be queued", logs.output[0])

    def test_a_worker_retries_after_1_5_and_15_minutes_then_alerts(self):
        order = SalesOrder.objects.get(order_no=self.placed["order_no"])
        task = tasks.send_order_confirmation
        broken = mock.patch("django.core.mail.EmailMultiAlternatives.send",
                            side_effect=smtplib.SMTPServerDisconnected("gone"))
        for retries, countdown in enumerate((60, 300, 900)):
            with self.subTest(retries=retries), broken, \
                    mock.patch.object(task, "retry", side_effect=RuntimeError("queued")) as retry:
                task.push_request(retries=retries, is_eager=False)
                try:
                    with self.assertRaises(RuntimeError):
                        task.run(order.pk)
                finally:
                    task.pop_request()
                self.assertEqual(retry.call_args.kwargs["countdown"], countdown)
        task.push_request(retries=3, is_eager=False)
        try:
            with broken, self.assertLogs("apps.core.alerts", "ERROR") as logs:
                self.assertEqual(task.run(order.pk), "failed")
        finally:
            task.pop_request()
        self.assertIn("could not be sent", logs.output[0])
        self.assertNotIn("anu@example.com", logs.output[0])

    @override_settings(STORE_PUBLIC_URL="")
    def test_no_store_address_sends_nothing_and_alerts(self):
        with self.assertLogs("apps.core.alerts", "ERROR") as logs:
            self.pay()
        self.assertEqual(mail.outbox, [])
        self.assertIn("STORE_PUBLIC_URL", logs.output[0])

    def test_names_read_as_typed(self):
        Customer.objects.update(name="Anu & O'Brien <b>")
        self.pay()
        message = mail.outbox[0]
        self.assertIn("Hello Anu & O'Brien <b>,", message.body)  # plain text is not HTML
        self.assertIn("Anu &amp; O&#x27;Brien &lt;b&gt;", message.alternatives[0][0])  # HTML is escaped
