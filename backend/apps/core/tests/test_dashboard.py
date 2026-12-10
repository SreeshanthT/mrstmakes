from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework.test import APITestCase

from apps.catalog.models import FilamentSpool
from apps.core import dashboard
from apps.core.tests.factories import finished_batch_lot, make_printer, make_product, make_spool, make_user
from apps.production import services as production
from apps.production.models import PrintBatch, PrintRun
from apps.sales import services as sales
from apps.sales.models import Channel, Customer

URL = "/api/v1/dashboard/"
COST_KEYS = {"stock_value", "unit_cost"}


def keys_deep(data):
    if isinstance(data, dict):
        return set(data) | set().union(*(keys_deep(v) for v in data.values())) if data else set()
    if isinstance(data, list):
        return set().union(*(keys_deep(v) for v in data)) if data else set()
    return set()


class DashboardTests(APITestCase):
    def setUp(self):
        self.users = {r: make_user(r.lower(), r) for r in ("Owner", "Production", "Packing", "Support")}
        owner = self.owner = self.users["Owner"]
        self.p1, self.p2 = make_printer("A1-01"), make_printer("A1-02")
        self.spool = make_spool(grams=5000)
        # dino: 9 good on P1 (cost 9.18 each); reorder level 12 -> below, print 2*12-9 = 15
        self.dino = make_product("DSK-001", reorder_level=12)
        _, self.lot = finished_batch_lot(owner, self.dino, self.p1, self.spool, qty=9, good=9)
        # cube: 7 good + 3 rejected on P2; level 5 -> fine
        self.cube = make_product("BRN-002", name="Puzzle cube", reorder_level=5)
        finished_batch_lot(owner, self.cube, self.p2, self.spool, qty=10, good=7)
        # an old batch on P2 outside the 30-day reject window
        old, _ = finished_batch_lot(owner, self.cube, self.p2, self.spool, qty=4, good=0)
        long_ago = timezone.now() - timedelta(days=40)
        PrintBatch.objects.filter(pk=old.pk).update(started_at=long_ago - timedelta(hours=2), ended_at=long_ago)
        PrintRun.objects.filter(batch=old).update(started_at=long_ago - timedelta(hours=2), ended_at=long_ago)
        # printing now on P1
        self.printing = production.plan_batch(actor=owner, product=self.cube, qty_planned=6)
        production.assign_printer(actor=owner, printer_id=self.p1.pk, batch_id=self.printing.pk)
        production.start_run(actor=owner, batch_id=self.printing.pk, printer_id=self.p1.pk)
        # one order ready, one new
        amazon, customer = Channel.objects.get(code="amazon"), Customer.objects.create(name="Anu")
        for ref, confirm in (("402-1", True), ("402-2", False)):
            order = sales.create_order(actor=owner, channel=amazon, customer=customer, channel_order_ref=ref,
                                       items=[{"product": self.dino, "qty": 1}])
            if confirm:
                sales.confirm_order(actor=owner, order_id=order.pk)
        self.low_spool = make_spool(grams=60)

    def get(self, role):
        self.client.force_authenticate(self.users[role])
        res = self.client.get(URL)
        self.assertEqual(res.status_code, 200, res.data)
        return res.data

    def test_owner_sees_every_section_with_numbers(self):
        data = self.get("Owner")
        self.assertEqual(set(data) - {"role"}, set(dashboard.SECTION_PERMS))
        self.assertTrue(all(isinstance(b["id"], int) for b in data["printing_now"]))  # for a link to the batch
        self.assertEqual([(b["batch"], b["printer"], b["qty"]) for b in data["printing_now"]],
                         [(self.printing.batch_no, "A1-01", 6)])
        self.assertEqual({p["printer"]: p["status"] for p in data["printers"]}, {"A1-01": "busy", "A1-02": "free"})
        self.assertEqual((data["orders_by_status"]["ready"], data["orders_by_status"]["new"], data["ready_to_pack"]),
                         (1, 1, 1))
        # dino: 9 on hand, 1 reserved -> 8 available, level 12 -> print 2*12-8 = 16
        self.assertEqual(data["low_stock"], [{"product": "DSK-001", "name": "Desk dino", "available": 8,
                                              "reorder_level": 12, "print_more": 16,
                                              "unit_cost": str(self.lot.unit_cost)}])
        self.assertEqual([s["spool"] for s in data["low_spools"]], [self.low_spool.pk])
        # P2 in the last 30 days: 7 good, 3 rejected -> 30.0 %; the 40-day-old batch is left out
        self.assertEqual({r["printer"]: (r["good"], r["rejected"], r["reject_pct"]) for r in data["reject_rate"]},
                         {"A1-01": (9, 0, "0.0"), "A1-02": (7, 3, "30.0")})
        expected_value = sum(lot.on_hand * lot.unit_cost for lot in self.dino.lots.all()) + sum(
            lot.on_hand * lot.unit_cost for lot in self.cube.lots.all())
        self.assertEqual(Decimal(data["stock_value"]), expected_value.quantize(Decimal("0.01")))

    def test_sections_and_no_costs_for_other_roles(self):
        production = {"printing_now", "printers", "low_stock", "low_spools", "reject_rate", "ledger", "stock",
                      "orders_in_production"}
        sales = {"orders_by_status", "sales", "pending", "stock"}
        for role, sections in (("Production", production), ("Packing", sales | {"ready_to_pack"}),
                               ("Support", sales)):
            data = self.get(role)
            self.assertEqual(set(data) - {"role"}, sections, role)
            self.assertFalse(keys_deep(data) & COST_KEYS, role)
        self.assertEqual(self.get("Production")["role"], "Production Manager")
        self.assertEqual(self.get("Production")["low_stock"][0]["print_more"], 16)

    def test_low_stock_rules(self):
        self.assertEqual(dashboard.suggest_print(12, 8), 16)
        self.cube.reorder_level = 7  # 7 available, not below
        self.cube.save()
        self.dino.reorder_level = 0  # alert off
        self.dino.save()
        self.assertEqual(dashboard.low_stock(), [])
        make_product("LTH-A5", tracking_level="unit", reorder_level=3)  # made to order: never stock
        self.assertNotIn("LTH-A5", [r["product"] for r in dashboard.low_stock()])

    def test_spool_threshold_is_a_setting(self):
        from apps.core.models import Setting

        Setting.objects.create(key="spool_low_grams", value="50")
        self.assertEqual(dashboard.low_spools(), [])
        FilamentSpool.objects.filter(pk=self.low_spool.pk).update(grams_left=Decimal("10"))
        self.assertEqual([s["spool"] for s in dashboard.low_spools()], [self.low_spool.pk])

    def test_anonymous_and_roleless_refused(self):
        from django.contrib.auth.models import User

        self.assertEqual(self.client.get(URL).status_code, 401)
        self.client.force_authenticate(User.objects.create_user("nobody", password="pw12345"))
        res = self.client.get(URL)
        self.assertEqual((res.status_code, res.data["error"]["code"]), (403, "no_role"))

    def test_empty_spool_and_bad_threshold(self):
        from apps.core.models import Setting

        FilamentSpool.objects.filter(pk=self.low_spool.pk).update(grams_left=Decimal("0"))
        self.assertEqual(dashboard.low_spools(), [])
        FilamentSpool.objects.filter(pk=self.low_spool.pk).update(grams_left=Decimal("60"))
        Setting.objects.create(key="spool_low_grams", value="abc")  # e.g. stored through the admin
        self.assertEqual([s["spool"] for s in dashboard.low_spools()], [self.low_spool.pk])  # default 100 used

    def test_query_count_does_not_grow_with_products(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.get("Owner")  # warm-up: the user's permissions are cached on it after the first request
        with CaptureQueriesContext(connection) as first:
            self.get("Owner")
        for i in range(5):
            p = make_product(f"LOW-{i}", reorder_level=3)
            finished_batch_lot(self.owner, p, make_printer(f"X-{i}"), self.spool, qty=1, good=1)
        with self.assertNumQueries(len(first.captured_queries)):
            self.get("Owner")


class OrdersInProductionTests(APITestCase):
    """The dashboard card of made-to-order orders with their print batches (#374)."""

    def setUp(self):
        from apps.core.tests.factories import batches_by_hand
        from apps.fulfilment.models import LithophaneUnit

        batches_by_hand()  # the batches are planned below
        self.owner = make_user("owner", "Owner")
        self.printer = make_printer("A1-01")
        self.litho = make_product("LTH-A5", name="Lithophane A5", tracking_level="unit")
        self.whatsapp, self.anu = Channel.objects.get(code="whatsapp"), Customer.objects.create(name="Anu")
        self.old = self.order(3, days_ago=5)
        self.new = self.order(1, days_ago=1)
        LithophaneUnit.objects.filter(order_item__order__in=[self.old, self.new]).update(
            status="approved", approved_at=timezone.now())
        old_units = list(LithophaneUnit.objects.filter(order_item__order=self.old).order_by("id"))
        self.a = production.plan_batch(actor=self.owner, product=self.litho, lithophane_units=[old_units[0].pk])
        production.assign_printer(actor=self.owner, printer_id=self.printer.pk, batch_id=self.a.pk)
        self.b = production.plan_batch(actor=self.owner, product=self.litho,
                                       lithophane_units=[u.pk for u in old_units[1:]])
        stock = make_product("DSK-1")
        self.stock_only = sales.create_order(actor=self.owner, channel=self.whatsapp, customer=self.anu,
                                             items=[{"product": stock, "qty": 1}])  # not made to order: left out

    def order(self, qty, days_ago):
        from apps.sales.models import SalesOrder

        order = sales.create_order(actor=self.owner, channel=self.whatsapp, customer=self.anu,
                                   items=[{"product": self.litho, "qty": qty}])
        SalesOrder.objects.filter(pk=order.pk).update(placed_at=timezone.now() - timedelta(days=days_ago))
        return sales.confirm_order(actor=self.owner, order_id=order.pk)

    def test_orders_oldest_first_with_their_batches(self):
        self.client.force_authenticate(self.owner)
        card = self.client.get(URL).data["orders_in_production"]
        self.assertEqual(card["count"], 2)
        old, new = card["orders"]
        self.assertEqual((old["order_no"], old["customer"], old["days"]), (self.old.order_no, "Anu", 5))
        self.assertEqual(old["batches"], [
            {"id": self.a.pk, "batch_no": self.a.batch_no, "product": "LTH-A5", "units": 1, "status": "planned",
             "has_printer": True},
            {"id": self.b.pk, "batch_no": self.b.batch_no, "product": "LTH-A5", "units": 2, "status": "planned",
             "has_printer": False},
        ])
        self.assertEqual(old["not_in_batch"], 0)
        self.assertEqual((new["order_no"], new["batches"], new["not_in_batch"]), (self.new.order_no, [], 1))

    def test_a_cancelled_batch_puts_its_units_back_to_wait(self):
        production.cancel_batch(actor=self.owner, batch_id=self.b.pk)
        old = dashboard.orders_in_production()["orders"][0]
        self.assertEqual(([b["id"] for b in old["batches"]], old["not_in_batch"]), ([self.a.pk], 2))

    def test_units_waiting_for_the_customer_are_preparing_not_waiting(self):
        from apps.fulfilment.models import LithophaneUnit

        LithophaneUnit.objects.filter(order_item__order=self.new).update(status="awaiting_photo", approved_at=None)
        new = dashboard.orders_in_production()["orders"][1]
        self.assertEqual((new["not_in_batch"], new["preparing"]), (0, 1))

    def test_a_rejected_unit_waits_for_a_reprint_next_to_its_closed_batch(self):
        from apps.core.tests.factories import make_spool, print_run
        from apps.fulfilment.models import LithophaneUnit

        production.cancel_batch(actor=self.owner, batch_id=self.b.pk)  # one plate for the first unit only
        unit = LithophaneUnit.objects.get(batch=self.a)
        print_run(self.owner, self.a, self.printer, make_spool(), hours=1, grams="10")
        production.qc_batch(actor=self.owner, batch_id=self.a.pk, rejected_units=[unit.pk])
        old = dashboard.orders_in_production()["orders"][0]
        self.assertEqual([(b["id"], b["status"], b["units"]) for b in old["batches"]], [(self.a.pk, "closed", 1)])
        self.assertEqual(old["not_in_batch"], 3)  # the reject and the two released by the cancel

    def test_honeycomb_pieces_count_too(self):
        from apps.catalog.models import Product
        from apps.honeycomb.models import HoneycombUnit

        hc = Product.objects.create(sku="HC-T", name="Honeycomb", category="honeycomb", tracking_level="unit")
        order = sales.create_order(actor=self.owner, channel=self.whatsapp, customer=self.anu,
                                   items=[{"product": hc, "qty": 2}])
        order = sales.confirm_order(actor=self.owner, order_id=order.pk)  # no quote: awaiting their build
        first = HoneycombUnit.objects.filter(order_item__order=order).order_by("id").first()
        HoneycombUnit.objects.filter(pk=first.pk).update(status="built")
        batch = production.plan_batch(actor=self.owner, product=hc, honeycomb_units=[first.pk])
        row = next(o for o in dashboard.orders_in_production()["orders"] if o["id"] == order.pk)
        self.assertEqual([(b["id"], b["product"], b["units"]) for b in row["batches"]], [(batch.pk, "HC-T", 1)])
        self.assertEqual((row["not_in_batch"], row["preparing"]), (0, 1))

    def test_production_sees_no_customer(self):
        self.client.force_authenticate(make_user("maker", "Production"))
        orders = self.client.get(URL).data["orders_in_production"]["orders"]
        self.assertEqual({o["customer"] for o in orders}, {None})

    def test_roles(self):
        for role, sees in (("Production", True), ("Packing", False), ("Support", False)):
            self.client.force_authenticate(make_user(role.lower(), role))
            self.assertEqual("orders_in_production" in self.client.get(URL).data, sees, role)

    def test_query_count_does_not_grow_with_orders(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as first:
            dashboard.orders_in_production()
        for _ in range(3):
            self.order(2, days_ago=2)
        with self.assertNumQueries(len(first.captured_queries)):
            dashboard.orders_in_production()
