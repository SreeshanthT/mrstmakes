from rest_framework.test import APITestCase

from apps.core.models import AuditLog
from apps.core.tests.factories import make_product, make_user
from apps.production import services as production

URL = "/api/v1/audit/"


class AuditApiTests(APITestCase):
    def setUp(self):
        self.users = {r: make_user(r.lower(), r) for r in ("Owner", "Production", "Packing", "Support")}
        planner = self.users["Production"]
        self.batch = production.plan_batch(actor=planner, product=make_product(), qty_planned=3)
        production.cancel_batch(actor=self.users["Owner"], batch_id=self.batch.pk)
        self.client.force_authenticate(self.users["Owner"])

    def rows(self, **params):
        res = self.client.get(URL, params)
        self.assertEqual(res.status_code, 200, res.data)
        return res.data["results"]

    def test_batch_history_newest_first(self):
        rows = self.rows(table="production_printbatch", row=str(self.batch.pk))
        self.assertEqual([(r["action"], r["actor"]) for r in rows], [("update", "owner"), ("create", "production")])
        self.assertEqual(rows[0]["after"]["status"], "cancelled")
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

    def test_date_range_is_ist_days_both_ends_included(self):
        import datetime

        from django.utils import timezone

        AuditLog.objects.all().delete()
        ist = timezone.get_current_timezone()
        for n, when in enumerate((datetime.datetime(2026, 12, 1, 0, 10, tzinfo=ist),    # just after IST midnight
                                  datetime.datetime(2026, 12, 2, 23, 50, tzinfo=ist),   # late on the 2nd
                                  datetime.datetime(2026, 12, 3, 0, 5, tzinfo=ist))):
            row = AuditLog.objects.create(action="update", table_name="sales_channel", row_id=str(n))
            AuditLog.objects.filter(pk=row.pk).update(occurred_at=when)
        rows = lambda **p: sorted(r["row"] for r in self.rows(**p))  # noqa: E731
        self.assertEqual(rows(**{"from": "2026-12-01", "to": "2026-12-02"}), ["0", "1"])
        self.assertEqual(rows(**{"from": "2026-12-03"}), ["2"])
        self.assertEqual(rows(to="2026-11-30"), [])
        for params, field in (({"from": "1-12-2026"}, "from"), ({"from": "2026-12-03", "to": "2026-12-01"}, "from"),
                              ({"to": "x"}, "to"), ({"to": "9999-12-31"}, "to"), ({"from": "0001-01-01"}, "from"),
                              ({"from": "20261201"}, "from"), ({"to": "2026-W49-1"}, "to")):
            res = self.client.get(URL, params)
            self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, [field]))

    def test_tables_lists_each_table_once(self):
        AuditLog.objects.create(action="update", table_name="sales_channel", row_id="1")
        AuditLog.objects.create(action="update", table_name="sales_channel", row_id="2")
        res = self.client.get(URL + "tables/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data, sorted(set(AuditLog.objects.values_list("table_name", flat=True))))
        self.assertEqual(res.data.count("sales_channel"), 1)

    def test_non_owners_refused(self):
        for role in ("Production", "Packing", "Support"):
            self.client.force_authenticate(self.users[role])
            self.assertEqual(self.client.get(URL).status_code, 403, role)
            self.assertEqual(self.client.get(URL + "tables/").status_code, 403, role)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(URL).status_code, 401)

    def test_read_only(self):
        before = list(AuditLog.objects.values_list("id", "after_json"))
        row = f"{URL}?table=production_printbatch"
        for method in ("post", "patch", "put", "delete"):
            res = getattr(self.client, method)(row, {"action": "delete"}, format="json")
            self.assertEqual(res.status_code, 405, method)
        self.assertEqual(list(AuditLog.objects.values_list("id", "after_json")), before)
