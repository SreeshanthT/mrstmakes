from rest_framework.test import APITestCase

from apps.core.models import AuditLog
from apps.core.tests.factories import make_printer, make_product, make_user
from apps.production import services as production

URL = "/api/v1/audit/"


class AuditApiTests(APITestCase):
    def setUp(self):
        self.users = {r: make_user(r.lower(), r) for r in ("Owner", "Production", "Packing", "Support")}
        planner = self.users["Production"]
        self.batch = production.plan_batch(actor=planner, printer=make_printer(), product=make_product(), qty_planned=3)
        production.start_batch(actor=self.users["Owner"], batch_id=self.batch.pk)
        self.client.force_authenticate(self.users["Owner"])

    def rows(self, **params):
        res = self.client.get(URL, params)
        self.assertEqual(res.status_code, 200, res.data)
        return res.data["results"]

    def test_batch_history_newest_first(self):
        rows = self.rows(table="production_printbatch", row=str(self.batch.pk))
        self.assertEqual([(r["action"], r["actor"]) for r in rows], [("update", "owner"), ("create", "production")])
        self.assertEqual(rows[0]["after"], {"status": "printing"})
        self.assertEqual(rows[1]["after"]["batch_no"], self.batch.batch_no)
        self.assertEqual(set(rows[0]), {"id", "occurred_at", "actor", "action", "table", "row", "before", "after"})

    def test_filters(self):
        AuditLog.objects.create(actor=None, action="update", table_name="sales_channel", row_id="1")
        self.assertEqual(len(self.rows(table="sales_channel")), 1)
        self.assertEqual(self.rows(table="sales_channel")[0]["actor"], None)  # a system job
        self.assertEqual(len(self.rows(action="create", table="production_printbatch")), 1)
        self.assertEqual([r["actor"] for r in self.rows(actor="production")], ["production"])
        self.assertEqual(self.rows(row="no-such-row"), [])
        self.assertEqual(self.client.get(URL).data["count"], AuditLog.objects.count())

    def test_non_owners_refused(self):
        for role in ("Production", "Packing", "Support"):
            self.client.force_authenticate(self.users[role])
            self.assertEqual(self.client.get(URL).status_code, 403, role)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(URL).status_code, 401)

    def test_read_only(self):
        before = list(AuditLog.objects.values_list("id", "after_json"))
        row = f"{URL}?table=production_printbatch"
        for method in ("post", "patch", "put", "delete"):
            res = getattr(self.client, method)(row, {"action": "delete"}, format="json")
            self.assertEqual(res.status_code, 405, method)
        self.assertEqual(list(AuditLog.objects.values_list("id", "after_json")), before)
