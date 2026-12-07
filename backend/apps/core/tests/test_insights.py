"""The dashboard's sales, stock, margin and pending sections (#354)."""
import datetime
from decimal import Decimal

from django.utils import timezone
from rest_framework.test import APITestCase

from apps.core import insights
from apps.core.tests.factories import finished_batch_lot, make_printer, make_product, make_spool, make_user
from apps.inventory import services as inventory
from apps.sales.models import Channel, Customer, OrderItem, SalesOrder

IST = timezone.get_current_timezone()
TODAY = datetime.date(2026, 12, 7)


def at(day, hour=12, minute=0):
    return datetime.datetime.combine(day, datetime.time(hour, minute), tzinfo=IST)


class InsightsTests(APITestCase):
    def setUp(self):
        self.owner = make_user("owner")
        self.web, _ = Channel.objects.get_or_create(code="website", defaults={"kind": "website"})
        self.wa, _ = Channel.objects.get_or_create(code="whatsapp", defaults={"kind": "whatsapp"})
        self.customer = Customer.objects.create(name="Anu")
        self.dino = make_product("DINO-01", name="Dino", shop_published=False)
        self.cube = make_product("CUBE-01", name="Cube")
        self.never = make_product("NEW-01", name="Never")
        self.litho = make_product("LIT", name="Lithophane", tracking_level="unit")
        printer, spool = make_printer(), make_spool(grams=5000)
        _, self.dino_lot = finished_batch_lot(self.owner, self.dino, printer, spool, qty=5, good=5)
        _, self.cube_lot = finished_batch_lot(self.owner, self.cube, printer, spool, qty=2, good=2)
        inventory.adjust(actor=self.owner, lot=self.cube_lot, qty=-2, reason="broken")  # cube is out
        self.n = 0

    def order(self, when, status="confirmed", channel=None, lines=(), total="100.00", **kw):
        self.n += 1
        order = SalesOrder.objects.create(
            order_no=f"MST-{30000 + self.n}", channel=channel or self.web, channel_order_ref=f"R{self.n}",
            customer=self.customer, placed_at=when, status=status, total=Decimal(total), **kw)
        for product, qty, price, *cost in lines:
            OrderItem.objects.create(order=order, product=product, qty=qty, unit_price=Decimal(price),
                                     unit_cost=Decimal(cost[0]) if cost else None)
        return order

    def test_sales_totals_count_only_orders_that_went_ahead(self):
        self.order(at(TODAY, 0, 10), lines=[(self.dino, 2, "100")], total="236.00")  # just after IST midnight
        self.order(at(TODAY - datetime.timedelta(days=1), 23, 50), channel=self.wa, status="delivered",
                   lines=[(self.litho, 1, "500")], total="590.00")
        for status in ("new", "cancelled", "returned"):
            self.order(at(TODAY), status=status, lines=[(self.dino, 9, "100")], total="999.00")
        self.order(at(TODAY - datetime.timedelta(days=8)), lines=[(self.dino, 1, "100")], total="118.00")  # previous
        data = insights.sales(7, today=TODAY)
        self.assertEqual(data["today"], {"orders": 1, "units": 2, "revenue": "236.00"})
        self.assertEqual(data["period"], {"orders": 2, "units": 3, "revenue": "826.00"})
        self.assertEqual(data["previous"], {"orders": 1, "units": 1, "revenue": "118.00"})
        self.assertEqual(len(data["daily"]), 7)
        self.assertEqual(data["daily"][-1], {"date": "2026-12-07", "orders": 1, "revenue": "236.00"})
        self.assertEqual(data["daily"][-2], {"date": "2026-12-06", "orders": 1, "revenue": "590.00"})
        self.assertEqual(data["daily"][0], {"date": "2026-12-01", "orders": 0, "revenue": "0.00"})
        self.assertEqual(data["by_channel"], [{"channel": "whatsapp", "orders": 1, "revenue": "590.00"},
                                              {"channel": "website", "orders": 1, "revenue": "236.00"}])
        self.assertEqual(data["by_kind"], [{"kind": "made_to_order", "units": 1, "value": "500.00"},
                                           {"kind": "stocked", "units": 2, "value": "200.00"}])
        self.assertEqual([(t["sku"], t["units"]) for t in data["top_products"]], [("DINO-01", 2), ("LIT", 1)])

    def test_stock_lists(self):
        self.order(at(TODAY), lines=[(self.dino, 1, "100")])
        data = insights.stock(30, today=TODAY)
        self.assertEqual([r["sku"] for r in data["out_of_stock"]["rows"]], ["CUBE-01"])
        self.assertEqual([r["sku"] for r in data["never_stocked"]["rows"]], ["NEW-01"])
        self.assertEqual(data["not_selling"]["count"], 0)  # dino sold in the period
        self.assertEqual(set(data["out_of_stock"]["rows"][0]), {"product", "sku", "name", "available", "in_shop"})
        self.assertEqual(insights.stock(7, today=TODAY + datetime.timedelta(days=10))["not_selling"]["rows"][0]["sku"],
                         "DINO-01")

    def test_margin_counts_only_costed_items(self):
        self.order(at(TODAY), lines=[(self.dino, 2, "100", "40"), (self.litho, 1, "500")])
        data = insights.margin(30, today=TODAY)
        self.assertEqual((data["value"], data["costed_value"], data["cost"], data["gross_margin"]),
                         ("700.00", "200.00", "80.00", "120.00"))
        self.assertEqual((data["margin_pct"], data["costed_pct"]), ("60.0", "28.6"))
        empty = insights.margin(7, today=TODAY - datetime.timedelta(days=60))
        self.assertEqual((empty["margin_pct"], empty["costed_pct"]), (None, None))

    def test_pending_splits_unpaid_from_to_confirm(self):
        old = self.order(at(TODAY - datetime.timedelta(days=3)), status="new", payment_mode="razorpay")
        self.order(at(TODAY), status="new", payment_mode="razorpay")
        self.order(at(TODAY), status="new", payment_mode="offline")
        data = insights.pending(self.owner)
        self.assertEqual(data["unpaid"]["count"], 2)
        self.assertEqual(data["unpaid"]["oldest"], old.placed_at)
        self.assertEqual(data["to_confirm"]["count"], 1)
        self.assertEqual((data["lithophane_units"], data["honeycomb_units"]), ({}, {}))

    def test_dashboard_takes_a_period_and_counts_its_queries(self):
        for n in range(5):
            self.order(timezone.now() - datetime.timedelta(days=n), lines=[(self.dino, 1, "100", "40")])
        self.client.force_authenticate(self.owner)
        res = self.client.get("/api/v1/dashboard/", {"days": "7"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual((res.data["sales"]["days"], len(res.data["sales"]["daily"])), (7, 7))
        self.assertIn("margin", res.data)
        res = self.client.get("/api/v1/dashboard/", {"days": "12"})
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["days"]))
        with self.assertNumQueries(6):
            insights.sales(30)
        with self.assertNumQueries(4):
            insights.stock(30)
        support = make_user("support", "Support")
        self.client.force_authenticate(support)
        data = self.client.get("/api/v1/dashboard/").data
        self.assertNotIn("margin", data)
        self.assertEqual(data["sales"]["days"], 30)
        self.assertIn("lithophane_units", data["pending"])  # Support approves lithophanes
        self.assertNotIn("honeycomb_units", data["pending"])  # but has no honeycomb screens
