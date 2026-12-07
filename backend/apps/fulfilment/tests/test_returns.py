from rest_framework.test import APITestCase

from apps.core.tests.factories import make_user
from apps.fulfilment import services
from apps.fulfilment.models import Shipment
from apps.inventory.models import StockMovement
from apps.inventory.services import available_for, find_mismatches
from apps.sales.models import SalesOrder

from .test_ship import ShipFixture


class ReturnRestockTests(ShipFixture, APITestCase):
    def setUp(self):
        super().setUp()
        self.users = {r: make_user(r.lower(), r) for r in ("Production", "Packing", "Support")}
        self.users["Owner"] = self.owner
        self.order = self.ready_order(qty=3)
        self.shipment = services.ship_order(
            actor=self.owner, order_id=self.order.pk, weight_g=380, dimensions_cm=[20, 15, 8]
        )
        self.item = self.order.items.get()

    def post(self, role, action, body=None, shipment=None):
        self.client.force_authenticate(self.users[role])
        return self.client.post(f"/api/v1/shipments/{(shipment or self.shipment).pk}/{action}/", body or {}, format="json")

    def restock_body(self, qty, item=None):
        return {"items": [{"order_item": (item or self.item).pk, "qty": qty, "reason": "inspected OK"}]}

    def test_rto_then_restock_goes_back_to_the_original_lot(self):
        before = available_for(self.dino)
        res = self.post("Support", "return", {"reason": "customer refused"})
        self.assertEqual((res.status_code, res.data["status"]), (200, "rto"))
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, SalesOrder.Status.RETURNED)

        res = self.post("Packing", "restock", self.restock_body(2))  # one unit was damaged
        self.assertEqual(res.status_code, 200, res.data)
        moves = StockMovement.objects.filter(movement_type="return_in", order_item=self.item)
        self.assertEqual(list(moves.values_list("lot_id", "qty", "reason")), [(self.lot.pk, 2, "inspected OK")])
        self.assertEqual(available_for(self.dino), before + 2)
        self.assertEqual(find_mismatches(), [])

    def test_over_restock_and_second_restock_refused(self):
        self.post("Owner", "return")
        res = self.post("Owner", "restock", self.restock_body(4))
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "restock_exceeds_shipped"))
        self.assertEqual(res.data["error"]["fields"]["items"][0]["restockable"], 3)
        self.assertEqual(self.post("Owner", "restock", self.restock_body(2)).status_code, 200)
        res = self.post("Owner", "restock", self.restock_body(2))  # only 1 left
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "restock_exceeds_shipped"))
        self.assertEqual(self.post("Owner", "restock", self.restock_body(1)).status_code, 200)
        self.assertEqual(find_mismatches(), [])

    def test_detail_lists_the_lines_with_what_may_still_be_restocked(self):
        self.client.force_authenticate(self.users["Packing"])
        url = f"/api/v1/shipments/{self.shipment.pk}/"
        detail = self.client.get(url).json()
        self.assertEqual(detail["order_status"], "shipped")
        line = {"order_item": self.item.pk, "sku": self.dino.sku, "name": self.dino.name, "qty": 3,
                "from_stock": True, "shipped": 3, "restockable": 3}
        self.assertEqual(detail["items"], [line])
        self.post("Owner", "return")
        self.post("Owner", "restock", self.restock_body(2))
        self.assertEqual(services.line_counts(self.order), {self.item.pk: (3, 1)})
        self.client.force_authenticate(self.users["Support"])
        detail = self.client.get(url).json()
        self.assertEqual((detail["order_status"], detail["items"][0]["restockable"]), ("returned", 1))

    def test_restock_needs_a_returned_order(self):
        res = self.post("Owner", "restock", self.restock_body(1))
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "wrong_status"))

    def test_item_from_another_order_and_duplicates_refused(self):
        other = self.ready_order(qty=1)
        self.post("Owner", "return")
        res = self.post("Owner", "restock", self.restock_body(1, item=other.items.get()))
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "not_in_order"))
        twice = {"items": [self.restock_body(1)["items"][0]] * 2}
        res = self.post("Owner", "restock", twice)
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "duplicate_item"))
        res = self.post("Owner", "restock", {"items": [{"order_item": self.item.pk, "qty": 1}]})  # no reason
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "validation_error"))

    def test_customer_return_of_delivered_shipment_keeps_the_reason(self):
        from apps.core.models import AuditLog

        Shipment.objects.filter(pk=self.shipment.pk).update(status="delivered")
        SalesOrder.objects.filter(pk=self.order.pk).update(status="delivered")
        res = self.post("Support", "return", {"reason": "wrong colour"})
        self.assertEqual((res.status_code, res.data["status"]), (200, "delivered"))
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "returned")
        row = AuditLog.objects.filter(table_name="fulfilment_shipment", row_id=str(self.shipment.pk),
                                      after_json__returned=True).get()
        self.assertEqual((row.after_json["reason"], row.after_json["kind"]), ("wrong colour", "customer_return"))

    def test_already_returned_refused(self):
        self.post("Owner", "return")
        res = self.post("Owner", "return")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "wrong_status"))

    def test_lost_shipment_refused(self):
        Shipment.objects.filter(pk=self.shipment.pk).update(status="lost")  # the order is still shipped
        res = self.post("Owner", "return")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "wrong_status"))
        self.assertEqual(res.data["error"]["fields"]["status"], "lost")
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "shipped")

    def test_restock_split_across_the_lots_it_shipped_from(self):
        from apps.core.tests.factories import finished_batch_lot, make_printer, make_spool

        _, lot_b = finished_batch_lot(self.owner, self.dino, make_printer("A1-02"), make_spool(), qty=9, good=9)
        order = self.ready_order(qty=8)  # lot A has 6 left, so 6 from A and 2 from B
        shipment = services.ship_order(actor=self.owner, order_id=order.pk, weight_g=380, dimensions_cm=[20, 15, 8])
        item = order.items.get()
        self.assertEqual(services.restockable(item), {self.lot.pk: 6, lot_b.pk: 2})
        self.post("Owner", "return", shipment=shipment)

        self.assertEqual(self.post("Packing", "restock", self.restock_body(4, item), shipment).status_code, 200)
        self.assertEqual(services.restockable(item), {self.lot.pk: 2, lot_b.pk: 2})
        self.assertEqual(self.post("Packing", "restock", self.restock_body(4, item), shipment).status_code, 200)
        self.assertEqual(services.restockable(item), {})
        per_lot = {}
        for lot_id, qty in StockMovement.objects.filter(movement_type="return_in", order_item=item) \
                .values_list("lot_id", "qty"):
            per_lot[lot_id] = per_lot.get(lot_id, 0) + qty
        self.assertEqual(per_lot, {self.lot.pk: 6, lot_b.pk: 2})
        self.assertEqual(find_mismatches(), [])

    def test_roles(self):
        self.assertEqual(self.post("Production", "return").status_code, 403)
        self.assertEqual(self.post("Production", "restock", self.restock_body(1)).status_code, 403)
        self.post("Owner", "return")
        self.assertEqual(self.post("Support", "restock", self.restock_body(1)).status_code, 403)
