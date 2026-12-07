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
        self.assertEqual(data["by_kind"], [{"kind": "lithophane", "units": 1, "value": "500.00"},
                                           {"kind": "stocked", "units": 2, "value": "200.00"}])
        self.assertEqual([(t["sku"], t["units"]) for t in data["top_products"]], [("DINO-01", 2), ("LIT", 1)])

    def test_kinds_follow_the_product_and_the_period_edges(self):
        honeycomb = make_product("HC-M", name="Honeycomb", tracking_level="unit")
        honeycomb.category = "honeycomb"
        honeycomb.save(update_fields=["category"])
        first = TODAY - datetime.timedelta(days=6)
        self.order(at(first, 0, 0), lines=[(honeycomb, 1, "900")], total="1062.00", channel=self.wa)  # WhatsApp
        self.order(at(first - datetime.timedelta(days=1), 23, 59), total="50.00")  # the last minute before
        data = insights.sales(7, today=TODAY)
        self.assertEqual(data["by_kind"], [{"kind": "honeycomb", "units": 1, "value": "900.00"}])
        self.assertEqual((data["period"]["revenue"], data["previous"]["revenue"]), ("1062.00", "50.00"))

    def test_stock_lists(self):
        self.order(at(TODAY), lines=[(self.dino, 1, "100")])
        data = insights.stock(30, today=TODAY)
        self.assertEqual([r["sku"] for r in data["out_of_stock"]["rows"]], ["CUBE-01"])
        self.assertEqual([r["sku"] for r in data["never_stocked"]["rows"]], ["NEW-01"])
        self.assertEqual(data["not_selling"]["count"], 0)  # dino sold in the period
        self.assertEqual(set(data["out_of_stock"]["rows"][0]), {"product", "sku", "name", "available", "in_shop"})
        self.assertEqual(insights.stock(7, today=TODAY + datetime.timedelta(days=10))["not_selling"]["rows"][0]["sku"],
                         "DINO-01")

    def test_stock_lists_cut_at_twenty_with_shop_products_first(self):
        for n in range(25):
            make_product(f"P-{n:02d}", name=f"Product {n}", shop_published=(n == 24), store_price=Decimal("99") if n == 24 else None)
        rows = insights.stock(30, today=TODAY)["never_stocked"]
        self.assertEqual((rows["count"], len(rows["rows"])), (26, 20))
        self.assertEqual(rows["rows"][0]["sku"], "P-24")

    def test_margin_counts_only_costed_items(self):
        self.order(at(TODAY), lines=[(self.dino, 2, "100", "40"), (self.litho, 1, "500")])
        data = insights.margin(30, today=TODAY)
        self.assertEqual((data["value"], data["costed_value"], data["cost"], data["gross_margin"]),
                         ("700.00", "200.00", "80.00", "120.00"))
        self.assertEqual((data["margin_pct"], data["costed_pct"]), ("60.0", "28.6"))
        empty = insights.margin(7, today=TODAY - datetime.timedelta(days=60))
        self.assertEqual((empty["margin_pct"], empty["costed_pct"]), (None, None))

    def test_pending_splits_what_each_new_order_waits_for(self):
        from apps.fulfilment.models import LithophaneUnit
        from apps.honeycomb.models import HoneycombUnit

        old = self.order(at(TODAY - datetime.timedelta(days=3)), status="new", payment_mode="razorpay")
        self.order(at(TODAY), status="new", payment_mode="razorpay")
        self.order(at(TODAY), status="new", payment_mode="offline")  # staff collect the money
        self.order(at(TODAY), status="new", payment_mode="offline", payment_status="paid")
        self.order(at(TODAY), status="new")  # entered by staff
        made = self.order(at(TODAY), status="in_production", lines=[(self.litho, 3, "500")])
        done = self.order(at(TODAY), status="shipped", lines=[(self.litho, 1, "500")])
        item, shipped_item = made.items.get(), done.items.get()
        now = timezone.now()
        for code, status in (("LP-1", "approved"), ("LP-2", "approved"), ("LP-3", "qc_done")):
            LithophaneUnit.objects.create(order_item=item, unit_code=code, status=status, approved_at=now)
        LithophaneUnit.objects.create(order_item=shipped_item, unit_code="LP-4", status="approved",
                                      approved_at=now)  # its order has shipped
        HoneycombUnit.objects.create(order_item=item, unit_code="HC-1", status="built")
        self.owner.has_perm("fulfilment.view_lithophaneunit")  # the user's permissions load once, before counting
        with self.assertNumQueries(3):
            data = insights.pending(self.owner)
        self.assertEqual((data["unpaid"]["count"], data["unpaid"]["oldest"]), (2, old.placed_at))
        self.assertEqual((data["to_collect"]["count"], data["to_confirm"]["count"]), (1, 2))
        self.assertEqual((data["lithophane_units"], data["honeycomb_units"]), ({"approved": 2}, {"built": 1}))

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
        with self.assertNumQueries(4):  # the items aggregate and the waste report's three reads
            insights.margin(30)
        # the 10-second poll asks only for what changes by the second
        live = self.client.get("/api/v1/dashboard/", {"live": "1"}).data
        self.assertFalse({"sales", "stock", "margin", "pending", "waste"} & set(live))
        self.assertIn("printers", live)
        support = make_user("support", "Support")
        self.client.force_authenticate(support)
        data = self.client.get("/api/v1/dashboard/").data
        self.assertNotIn("margin", data)
        self.assertEqual(data["sales"]["days"], 30)
        self.assertIn("lithophane_units", data["pending"])  # Support approves lithophanes
        self.assertNotIn("honeycomb_units", data["pending"])  # but has no honeycomb screens
