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

    def test_a_mail_failure_is_retried_then_alerted(self):
        order = SalesOrder.objects.get(order_no=self.placed["order_no"])
        SalesOrder.objects.filter(pk=order.pk).update(payment_status="paid")
        broken = mock.patch("django.core.mail.EmailMultiAlternatives.send",
                            side_effect=smtplib.SMTPServerDisconnected("gone"))
        with broken, mock.patch.object(tasks.send_order_confirmation, "retry",
                                       side_effect=RuntimeError("retry queued")) as retry:
            with self.assertRaises(RuntimeError):
                tasks.send_order_confirmation.apply(args=[order.pk], throw=True)
        self.assertEqual(retry.call_args.kwargs["countdown"], 60)
        task = tasks.send_order_confirmation
        with broken, mock.patch.object(type(task.request), "retries", task.max_retries, create=True), \
                self.assertLogs("apps.core.alerts", "ERROR") as logs:
            self.assertEqual(task.run(order.pk), "failed")
        self.assertIn("could not be sent", logs.output[0])
