"""Online payment fields on orders and the website channel (docs/05 "sales_order"; #173)."""
from decimal import Decimal
from importlib import import_module
from types import SimpleNamespace

from django.apps import apps as django_apps
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.core.tests.factories import make_product, make_user
from apps.sales import services
from apps.sales.models import Channel, Customer, SalesOrder


def order(ref: str, payment_ref: str = "") -> SalesOrder:
    o = services.create_order(actor=None, channel=Channel.objects.get(code="website"),
                              customer=Customer.objects.create(name=f"Customer {ref}"), channel_order_ref=ref,
                              items=[{"product": make_product(f"SKU-{ref}"), "qty": 1, "unit_price": Decimal("349")}])
    if payment_ref:
        SalesOrder.objects.filter(pk=o.pk).update(payment_ref=payment_ref)
    return o


class PaymentFieldTests(TestCase):
    def test_the_website_channel_exists_once_as_a_store_with_the_gateway_fee(self):
        channel = Channel.objects.get(code="website")
        self.assertEqual((channel.kind, channel.commission_pct), ("store", Decimal("2.00")))
        seed = import_module("apps.sales.migrations.0007_website_channel")
        seed.add_website(django_apps, None)  # running it again changes nothing
        self.assertEqual(Channel.objects.filter(code="website").count(), 1)

    def test_payment_ref_is_unique_when_set(self):
        order("W-1", "order_RZP1")
        with self.assertRaises(IntegrityError), transaction.atomic():
            order("W-2", "order_RZP1")
        order("W-3")  # blank refs repeat freely
        order("W-4")
        self.assertEqual(SalesOrder.objects.filter(payment_ref="").count(), 2)

    def test_every_order_gets_its_own_public_token(self):
        a, b = order("W-5"), order("W-6")
        self.assertNotEqual(a.public_token, b.public_token)
        self.assertEqual(a.public_token.version, 4)

    def test_the_migration_gives_existing_orders_their_own_tokens(self):
        migration = import_module("apps.sales.migrations.0006_order_payment_fields")
        updates = []

        class Rows(list):  # stands in for the queryset of orders that have no token yet
            def only(self, *fields):
                return self

            def update(self, **values):
                updates.append(values["public_token"])

        class FakeOrder:
            class objects:  # noqa: N801
                @staticmethod
                def filter(**kw):
                    return Rows([SimpleNamespace(pk=1), SimpleNamespace(pk=2)]) if "public_token__isnull" in kw else Rows()

        migration.fill_tokens(SimpleNamespace(get_model=lambda app, name: FakeOrder), None)
        self.assertEqual(len(updates), 2)
        self.assertNotEqual(*updates)


class StaffOrderDetailTests(APITestCase):
    def test_staff_see_the_payment_fields(self):
        o = order("W-9", "order_RZP9")
        SalesOrder.objects.filter(pk=o.pk).update(payment_id="pay_9", paid_at=timezone.now())
        self.client.force_authenticate(make_user())
        data = self.client.get(f"/api/v1/orders/{o.pk}/").data
        self.assertEqual((data["payment_ref"], data["payment_id"]), ("order_RZP9", "pay_9"))
        self.assertIsNotNone(data["paid_at"])
        self.assertEqual(data["public_token"], str(o.public_token))
        listed = self.client.get("/api/v1/orders/").data["results"][0]
        self.assertIn("paid_at", listed)
        self.assertNotIn("payment_ref", listed)
