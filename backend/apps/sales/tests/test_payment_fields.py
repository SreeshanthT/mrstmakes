"""Online payment fields on orders and the website channel (docs/05 "sales_order"; #173)."""
from decimal import Decimal
from importlib import import_module

from django.apps import apps as django_apps
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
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


class TokenMigrationTests(TransactionTestCase):
    """0006 on a database that already has orders: each gets its own token before the column turns unique."""

    serialized_rollback = True  # keep the seeded rows (roles, channels, settings) for the tests after this one

    def test_existing_orders_get_their_own_tokens(self):
        executor = MigrationExecutor(connection)
        before = [("sales", "0005_support_view_channel")]
        executor.migrate(before)
        old = executor.loader.project_state(before).apps
        channel = old.get_model("sales", "Channel").objects.get(code="amazon")
        customer = old.get_model("sales", "Customer").objects.create(name="Old customer")
        Order = old.get_model("sales", "SalesOrder")
        for n in (1, 2):
            Order.objects.create(order_no=f"MST-9000{n}", channel=channel, customer=customer,
                                 channel_order_ref=f"OLD-{n}", placed_at=timezone.now())
        executor = MigrationExecutor(connection)  # reload the graph after migrating
        executor.migrate(executor.loader.graph.leaf_nodes())
        tokens = list(SalesOrder.objects.filter(order_no__startswith="MST-9000").values_list("public_token", flat=True))
        self.assertEqual(len(tokens), 2)
        self.assertNotIn(None, tokens)
        self.assertNotEqual(*tokens)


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
