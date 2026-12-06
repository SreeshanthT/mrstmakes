from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APITestCase

from apps.core.tests.factories import make_user
from apps.fulfilment import services
from apps.fulfilment.models import ShipmentEvent

from .test_ship import ShipFixture

ROLES = ("Owner", "Production", "Packing", "Support")


class ShipmentApiTests(ShipFixture, APITestCase):
    def setUp(self):
        super().setUp()
        self.users = {r: make_user(r.lower(), r) for r in ROLES if r != "Owner"}
        self.users["Owner"] = self.owner
        self.first = self.ship(self.ready_order())
        self.second = self.ship(self.ready_order())

    def ship(self, order):
        return services.ship_order(actor=self.owner, order_id=order.pk, weight_g=380, dimensions_cm=[20, 15, 8])

    def get(self, role, url, params=None):
        self.client.force_authenticate(self.users[role])
        return self.client.get(url, params or {})

    def test_roles_with_shipments_can_list_and_read(self):
        for role in ("Owner", "Packing", "Support"):
            res = self.get(role, "/api/v1/shipments/")
            self.assertEqual((res.status_code, res.data["count"]), (200, 2), role)
            self.assertEqual(self.get(role, f"/api/v1/shipments/{self.first.pk}/").status_code, 200, role)

    def test_production_manager_cannot_read_shipments(self):
        self.assertEqual(self.get("Production", "/api/v1/shipments/").status_code, 403)
        self.assertEqual(self.get("Production", f"/api/v1/shipments/{self.first.pk}/").status_code, 403)

    def test_anonymous_refused_and_read_only(self):
        res = self.client.get("/api/v1/shipments/")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (401, "not_authenticated"))
        self.client.force_authenticate(self.owner)
        for res in (self.client.post("/api/v1/shipments/", {}, format="json"),
                    self.client.delete(f"/api/v1/shipments/{self.first.pk}/")):
            self.assertEqual((res.status_code, res.data["error"]["code"]), (403, "permission_denied"))

    def test_packing_finds_by_awb_and_downloads_label(self):
        res = self.get("Packing", "/api/v1/shipments/", {"search": self.second.awb})
        self.assertEqual([s["id"] for s in res.data["results"]], [self.second.pk])
        detail = self.get("Packing", f"/api/v1/shipments/{self.second.pk}/").data
        self.client.force_authenticate(None)  # the link itself is the permission, like a presigned URL
        label = self.client.get(detail["label_url"])
        self.assertEqual(label.status_code, 200)
        self.assertTrue(label.content.startswith(b"%PDF"))

    def test_label_key_never_exposed(self):
        order_detail = self.get("Owner", f"/api/v1/orders/{self.first.order_id}/").data
        payloads = [
            self.get("Owner", "/api/v1/shipments/").data["results"][0],
            self.get("Owner", f"/api/v1/shipments/{self.first.pk}/").data,
            order_detail["shipments"][0],
        ]
        for payload in payloads:
            self.assertNotIn("label_key", payload)
        self.client.force_authenticate(self.owner)
        res = self.client.post(f"/api/v1/orders/{self.ready_order().pk}/ship/",
                               {"weight_g": 380, "dimensions_cm": [20, 15, 8]}, format="json")
        self.assertNotIn("label_key", res.data)
        # no link in a response that may be replayed after the link expired; the detail gives a fresh one
        self.assertNotIn("label_url", res.data)
        self.assertTrue(self.get("Owner", f"/api/v1/shipments/{res.data['id']}/").data["label_url"])

    def test_filters(self):
        self.second.status = "in_transit"
        self.second.save()
        by_status = self.get("Support", "/api/v1/shipments/", {"status": "in_transit"}).data["results"]
        self.assertEqual([s["id"] for s in by_status], [self.second.pk])
        by_order = self.get("Support", "/api/v1/shipments/", {"order": self.first.order_id}).data["results"]
        self.assertEqual([s["id"] for s in by_order], [self.first.pk])
        by_no = self.get("Support", "/api/v1/shipments/", {"search": self.first.order.order_no}).data["results"]
        self.assertEqual([s["id"] for s in by_no], [self.first.pk])
        self.assertEqual(self.get("Support", "/api/v1/shipments/", {"order": "x"}).data["count"], 0)

    def test_detail_events_newest_first(self):
        now = timezone.now()
        for hours, status in ((3, "picked_up"), (1, "out_for_delivery"), (2, "in_transit")):
            ShipmentEvent.objects.create(shipment=self.first, status=status, occurred_at=now - timedelta(hours=hours))
        events = self.get("Packing", f"/api/v1/shipments/{self.first.pk}/").data["events"]
        self.assertEqual([e["status"] for e in events], ["out_for_delivery", "in_transit", "picked_up"])

    def test_unshipped_rows_sort_last_and_ordering_is_limited(self):
        from apps.fulfilment.models import Shipment

        odd = Shipment.objects.create(order=self.first.order, awb="NO-DATE-1")
        ids = [s["id"] for s in self.get("Owner", "/api/v1/shipments/").data["results"]]
        self.assertEqual(ids[-1], odd.pk)
        by_awb = [s["awb"] for s in self.get("Owner", "/api/v1/shipments/", {"ordering": "awb"}).data["results"]]
        self.assertEqual(by_awb, sorted(by_awb))

    def test_order_detail_shows_shipments(self):
        shipments = self.get("Support", f"/api/v1/orders/{self.first.order_id}/").data["shipments"]
        self.assertEqual([(s["awb"], s["status"]) for s in shipments], [(self.first.awb, "created")])
