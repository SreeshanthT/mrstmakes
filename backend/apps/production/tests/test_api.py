from rest_framework.test import APITestCase

from apps.core.tests.factories import make_printer, make_product, make_spool, make_user


class BatchApiTests(APITestCase):
    def setUp(self):
        self.owner = make_user("owner", "Owner")
        self.packing = make_user("packer", "Packing")
        self.product, self.printer, self.spool = make_product(), make_printer(), make_spool()

    def login(self, username):
        res = self.client.post("/api/v1/auth/login/", {"username": username, "password": "pw12345"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {res.data['token']}")
        return res.data

    def test_login_returns_role(self):
        self.assertEqual(self.login("packer")["role"], "Packing")

    def test_bad_login_uses_error_shape(self):
        res = self.client.post("/api/v1/auth/login/", {"username": "x", "password": "y"}, format="json")
        self.assertEqual(res.status_code, 401)
        self.assertEqual(res.data["error"]["code"], "bad_credentials")

    def test_anonymous_refused(self):
        self.assertEqual(self.client.get("/api/v1/batches/").status_code, 401)

    def test_packing_cannot_touch_production(self):
        self.login("packer")
        res = self.client.get("/api/v1/batches/")
        self.assertEqual(res.status_code, 403)

    def test_full_batch_flow_over_http(self):
        from datetime import timedelta

        from django.utils import timezone

        self.login("owner")
        res = self.client.post("/api/v1/batches/", {"product": self.product.pk, "qty_planned": 9}, format="json")
        self.assertEqual(res.status_code, 201)
        bid = res.data["id"]
        res = self.client.post(f"/api/v1/batches/{bid}/assign-printer/", {"printer": self.printer.pk}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        started = timezone.now() - timedelta(hours=3)
        res = self.client.post(f"/api/v1/batches/{bid}/runs/", {"printer": self.printer.pk, "started_at": started.isoformat()},
                               format="json")
        self.assertEqual(res.status_code, 201, res.data)
        run = res.data["id"]
        # a second run on the same printer is refused with the shared error shape
        again = self.client.post(f"/api/v1/batches/{bid}/runs/", {"printer": self.printer.pk}, format="json")
        self.assertEqual((again.status_code, again.data["error"]["code"]), (409, "printer_busy"))
        res = self.client.post(f"/api/v1/runs/{run}/finish/", {
            "ended_at": (started + timedelta(hours=2)).isoformat(), "qty": 9,
            "spools": [{"spool_id": self.spool.pk, "grams_used": "90.00"}],
        }, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        line = res.data["lines"][0]["id"]
        res = self.client.post(f"/api/v1/runs/{run}/qc/", {"lines": [{"line": line, "qty_good": 8, "qty_rejected": 1}]},
                               format="json")
        self.assertEqual(res.status_code, 200, res.data)
        res = self.client.post(f"/api/v1/batches/{bid}/close/", {"location": "A2"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["lot"]["on_hand"], 8)
        stock = self.client.get("/api/v1/stock/").data
        self.assertEqual(stock[0]["available"], 8)
        cost = self.client.get(f"/api/v1/batches/{bid}/cost/").data
        self.assertEqual(cost["cost_per_good_unit"], "10.33")
        self.assertEqual((cost["wear_cost"], cost["batch_cost"]), ("0.00", "82.60"))  # zero-cost test printer
        # the batch-level path is gone
        self.assertEqual(self.client.post(f"/api/v1/batches/{bid}/start/").status_code, 404)

    def test_cost_includes_wear(self):
        from apps.core.tests.factories import finished_batch_lot
        from decimal import Decimal

        printer = make_printer("A1-02", purchase_cost=Decimal("30000"), parts_budget=Decimal("6000"),
                               resale_value=Decimal("6000"))
        batch, _ = finished_batch_lot(self.owner, self.product, printer, self.spool, qty=9, good=9)
        self.login("owner")
        cost = self.client.get(f"/api/v1/batches/{batch.pk}/cost/").data
        self.assertEqual((cost["wear_cost"], cost["batch_cost"], cost["cost_per_good_unit"]),
                         ("12.00", "94.60", "10.51"))
        run = self.client.get(f"/api/v1/batches/{batch.pk}/").data["runs"][0]
        self.assertEqual((run["wear_rate"], run["wear_cost"]), ("6.0000", "12.00"))

    def test_production_sees_no_batch_costs(self):
        maker = make_user("maker", "Production")
        self.login("maker")
        costs = {"tariff", "filament_cost", "electricity_cost", "wear_rate", "wear_cost"}
        res = self.client.post("/api/v1/batches/", {"product": self.product.pk, "qty_planned": 2}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertFalse(costs & set(res.data))
        from apps.production import services

        services.assign_printer(actor=maker, printer_id=self.printer.pk, batch_id=res.data["id"])
        run = self.client.post(f"/api/v1/batches/{res.data['id']}/runs/", {"printer": self.printer.pk}, format="json").data
        self.assertEqual(run["status"], "printing")
        self.assertFalse(costs & set(run))
        listed = self.client.get("/api/v1/batches/").data["results"][0]
        self.assertFalse(costs & set(listed))
        self.assertFalse(costs & set(listed["runs"][0]))
        self.assertEqual(self.client.get(f"/api/v1/batches/{res.data['id']}/cost/").status_code, 403)

    def test_validation_error_shape(self):
        self.login("owner")
        res = self.client.post("/api/v1/batches/", {"qty_planned": 2}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data["error"]["code"], "validation_error")
        self.assertIn("product", res.data["error"]["fields"])

    def test_adjust_is_owner_only(self):
        from apps.core.tests.factories import finished_batch_lot
        _, lot = finished_batch_lot(self.owner, self.product, self.printer, self.spool)
        self.login("packer")
        res = self.client.post(f"/api/v1/lots/{lot.pk}/adjust/", {"qty": -1, "reason": "x"}, format="json")
        self.assertEqual(res.status_code, 403)
        self.login("owner")
        res = self.client.post(f"/api/v1/lots/{lot.pk}/adjust/", {"qty": -1, "reason": "damaged"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["on_hand"], 8)


class LotCostVisibilityTests(APITestCase):
    def setUp(self):
        self.owner = make_user("owner", "Owner")
        self.maker = make_user("maker", "Production")
        self.packer = make_user("packer", "Packing")
        self.product, self.printer, self.spool = make_product(), make_printer(), make_spool()

    def test_qc_answer_and_lots_hide_unit_cost_from_other_roles(self):
        from apps.core.tests.factories import print_run
        from apps.production import services

        batch = services.plan_batch(actor=self.owner, product=self.product, qty_planned=9)
        run = print_run(self.owner, batch, self.printer, self.spool, qty=9)
        services.qc_run(actor=self.owner, run_id=run.pk,
                        lines=[{"line": run.lines.get().pk, "qty_good": 9, "qty_rejected": 0}])
        self.client.force_authenticate(self.maker)
        res = self.client.post(f"/api/v1/batches/{batch.pk}/close/", {}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["lot"]["on_hand"], 9)
        self.assertNotIn("unit_cost", res.data["lot"])
        for user in (self.maker, self.packer):
            self.client.force_authenticate(user)
            self.assertNotIn("unit_cost", self.client.get("/api/v1/lots/").data["results"][0])
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.get("/api/v1/lots/").data["results"][0]["unit_cost"], "9.18")
