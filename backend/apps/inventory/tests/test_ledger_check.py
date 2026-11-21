import json
from io import StringIO

from django.conf import settings
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APITestCase

from apps.core.models import Setting
from apps.core.tests.factories import finished_batch_lot, make_printer, make_product, make_spool, make_user
from apps.inventory import tasks
from apps.inventory.models import StockLot
from apps.inventory.services import LEDGER_CHECK_KEY, last_ledger_check


class LedgerCheckCommandTests(TestCase):
    def setUp(self):
        self.owner = make_user()
        _, self.lot = finished_batch_lot(self.owner, make_product(), make_printer(), make_spool(), qty=9, good=9)

    def run_command(self):
        from django.core.management.base import CommandError

        out, err = StringIO(), StringIO()
        try:
            call_command("check_stock_ledger", stdout=out, stderr=err)
            code, message = 0, ""
        except CommandError as exc:
            code, message = exc.returncode, str(exc)
        return code, out.getvalue(), message

    def test_clean_ledger_exits_0(self):
        with self.assertNoLogs("apps.core.alerts", level="ERROR"):
            code, out, _ = self.run_command()
        self.assertEqual(code, 0)
        self.assertIn("ledger OK", out)
        self.assertEqual(json.loads(Setting.objects.get(key=LEDGER_CHECK_KEY).value)["count"], 0)
        self.assertFalse(last_ledger_check()["mismatch"])

    def test_changed_lot_exits_1_and_is_listed(self):
        StockLot.objects.filter(pk=self.lot.pk).update(on_hand=7)  # edited outside the ledger
        with self.assertLogs("apps.core.alerts", level="ERROR") as logs:
            code, out, err = self.run_command()
        self.assertEqual(code, 1)
        self.assertIn(f"lot {self.lot.pk}:", out)
        self.assertIn("1 lot(s)", err)
        self.assertIn("Owner alert: stock ledger mismatch in 1 lot(s)", logs.output[0])
        stored = json.loads(Setting.objects.get(key=LEDGER_CHECK_KEY).value)
        self.assertEqual((stored["count"], stored["lots"]), (1, [self.lot.pk]))
        self.assertEqual(last_ledger_check()["count"], 1)

    def test_stored_value_that_is_not_an_object_is_ignored(self):
        Setting.objects.create(key=LEDGER_CHECK_KEY, value="0")
        self.assertIsNone(last_ledger_check())

    def test_task_and_schedule(self):
        StockLot.objects.filter(pk=self.lot.pk).update(reserved=3)
        with self.assertLogs("apps.core.alerts", level="ERROR"):
            self.assertEqual(tasks.check_stock_ledger.apply().get(), 1)
        self.assertEqual(settings.CELERY_BEAT_SCHEDULE["check-stock-ledger"]["task"],
                         "apps.inventory.tasks.check_stock_ledger")


class LedgerFlagApiTests(APITestCase):
    def setUp(self):
        self.users = {r: make_user(r.lower(), r) for r in ("Owner", "Production", "Packing", "Support")}
        _, self.lot = finished_batch_lot(self.users["Owner"], make_product(), make_printer(), make_spool())

    def dashboard(self, role):
        self.client.force_authenticate(self.users[role])
        return self.client.get("/api/v1/dashboard/").data

    def test_flag_on_dashboard_for_owner_and_production(self):
        self.assertIsNone(self.dashboard("Owner")["ledger"])  # never run yet
        StockLot.objects.filter(pk=self.lot.pk).update(on_hand=1)
        with self.assertLogs("apps.core.alerts", level="ERROR"):
            tasks.check_stock_ledger.apply()
        for role in ("Owner", "Production"):
            flag = self.dashboard(role)["ledger"]
            self.assertEqual((flag["mismatch"], flag["count"]), (True, 1), role)
        for role in ("Packing", "Support"):
            self.assertNotIn("ledger", self.dashboard(role), role)

    def test_system_key_is_not_an_owner_setting(self):
        tasks.check_stock_ledger.apply()
        self.client.force_authenticate(self.users["Owner"])
        self.assertNotIn(LEDGER_CHECK_KEY, self.client.get("/api/v1/settings/").data)
        res = self.client.patch("/api/v1/settings/", {LEDGER_CHECK_KEY: "0"}, format="json")
        self.assertEqual(res.status_code, 400)
