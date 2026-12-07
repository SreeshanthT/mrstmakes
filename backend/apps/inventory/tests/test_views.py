"""The stock screen's API (#350): stock per product, lots by product, a lot's ledger and adjust over HTTP."""
from rest_framework.test import APITestCase

from apps.core.tests.factories import (
    finished_batch_lot, make_order_item, make_printer, make_product, make_spool, make_user,
)
from apps.inventory import services


class StockScreenApiTests(APITestCase):
    def setUp(self):
        self.owner = make_user("owner")
        self.product = make_product("DINO-01", name="Dino", reorder_level=20)
        self.other = make_product("CAT-01", name="Cat")
        self.printer, self.spool = make_printer(), make_spool()
        self.batch, self.lot = finished_batch_lot(self.owner, self.product, self.printer, self.spool, qty=9, good=9)
        self.lot.location = "Shelf A"
        self.lot.save(update_fields=["location"])

    def as_user(self, user):
        self.client.force_authenticate(user)

    def test_stock_rows_carry_low_lots_and_value_for_the_owner(self):
        self.as_user(self.owner)
        self.client.get("/api/v1/stock/")  # the session and permissions warm up first
        with self.assertNumQueries(2):  # the lot totals and the products, whatever the number of products
            rows = {r["sku"]: r for r in self.client.get("/api/v1/stock/").json()}
        dino = rows["DINO-01"]
        self.assertEqual((dino["on_hand"], dino["available"], dino["lots"], dino["low"]), (9, 9, 1, True))
        self.assertEqual(dino["value"], str((self.lot.unit_cost * 9).quantize(self.lot.unit_cost)))
        self.assertEqual((rows["CAT-01"]["lots"], rows["CAT-01"]["low"], rows["CAT-01"]["value"]), (0, False, "0.00"))
        self.assertIn("tracking_level", dino)

    def test_stock_value_is_hidden_without_view_costs(self):
        self.as_user(make_user("packer", role="Packing"))
        rows = self.client.get("/api/v1/stock/").json()
        self.assertTrue(rows)
        self.assertNotIn("value", rows[0])

    def test_lots_filter_by_product_and_stock(self):
        self.as_user(self.owner)
        _, empty = finished_batch_lot(self.owner, self.other, self.printer, self.spool, qty=2, good=2)
        services.adjust(actor=self.owner, lot=empty, qty=-2, reason="dropped")
        _, sold_out = finished_batch_lot(self.owner, self.product, self.printer, self.spool, qty=1, good=1)
        services.adjust(actor=self.owner, lot=sold_out, qty=-1, reason="dropped")
        both = self.client.get("/api/v1/lots/", {"product": self.product.pk}).json()["results"]
        self.assertEqual(sorted(lot["id"] for lot in both), sorted([self.lot.pk, sold_out.pk]))
        lots = self.client.get("/api/v1/lots/", {"product": self.product.pk, "in_stock": "true"}).json()["results"]
        self.assertEqual([lot["id"] for lot in lots], [self.lot.pk])
        self.assertEqual((lots[0]["sku"], lots[0]["product_name"], lots[0]["batch_no"], lots[0]["location"]),
                         ("DINO-01", "Dino", self.batch.batch_no, "Shelf A"))
        self.assertEqual(self.client.get("/api/v1/lots/", {"product": self.other.pk, "in_stock": "true"})
                         .json()["results"], [])
        self.assertEqual(self.client.get("/api/v1/lots/", {"product": "x"}).json()["results"], [])

    def test_movements_name_the_actor_and_the_order(self):
        self.as_user(self.owner)
        item = make_order_item(self.product, qty=2)
        services.reserve(actor=self.owner, order_item=item)
        moves = self.client.get(f"/api/v1/lots/{self.lot.pk}/movements/").json()
        self.assertEqual([m["movement_type"] for m in moves], ["batch_in", "reserve"])
        self.assertEqual((moves[0]["actor_name"], moves[0]["order_no"]), ("owner", None))
        self.assertEqual((moves[1]["order_id"], moves[1]["order_no"]), (item.order_id, item.order.order_no))

    def test_adjust_over_http(self):
        self.as_user(self.owner)
        url = f"/api/v1/lots/{self.lot.pk}/adjust/"
        answer = self.client.post(url, {"qty": -2, "reason": "counted"}, format="json")
        self.assertEqual(answer.status_code, 200, answer.content)
        self.assertEqual(answer.json()["on_hand"], 7)
        services.reserve(actor=self.owner, order_item=make_order_item(self.product, qty=5))
        refused = self.client.post(url, {"qty": -3, "reason": "counted"}, format="json")
        self.assertEqual((refused.status_code, refused.json()["error"]["code"]), (409, "below_reserved"))

    def test_a_made_to_order_product_is_never_low(self):
        self.as_user(self.owner)
        make_product("LIT-01", name="Lithophane", tracking_level="unit", reorder_level=5)
        rows = {r["sku"]: r for r in self.client.get("/api/v1/stock/").json()}
        self.assertFalse(rows["LIT-01"]["low"])

    def test_adjust_refuses_a_huge_count(self):
        self.as_user(self.owner)
        answer = self.client.post(f"/api/v1/lots/{self.lot.pk}/adjust/", {"qty": 10**10, "reason": "x"}, format="json")
        self.assertEqual(answer.status_code, 400)

    def test_packing_can_view_but_not_adjust(self):
        self.as_user(make_user("packer", role="Packing"))
        self.assertEqual(self.client.get(f"/api/v1/lots/{self.lot.pk}/movements/").status_code, 200)
        answer = self.client.post(f"/api/v1/lots/{self.lot.pk}/adjust/", {"qty": 1, "reason": "x"}, format="json")
        self.assertEqual(answer.status_code, 403)
