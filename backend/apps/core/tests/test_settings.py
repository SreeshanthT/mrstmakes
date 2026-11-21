from datetime import timedelta
from decimal import Decimal

from rest_framework.test import APITestCase

from apps.core.models import AuditLog, Setting
from apps.core.services import DEFAULTS, SETTING_RULES
from apps.core.tests.factories import make_printer, make_product, make_spool, make_user

URL = "/api/v1/settings/"


class SettingsApiTests(APITestCase):
    def setUp(self):
        self.users = {r: make_user(r.lower(), r) for r in ("Owner", "Production", "Packing", "Support")}
        self.client.force_authenticate(self.users["Owner"])

    def patch(self, body):
        return self.client.patch(URL, body, format="json")

    def test_every_default_has_a_rule(self):
        self.assertEqual(set(DEFAULTS), set(SETTING_RULES))

    def test_owner_reads_every_key_with_defaults(self):
        res = self.client.get(URL)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(set(res.data), set(DEFAULTS))
        self.assertEqual(res.data["electricity_rate_per_kwh"]["value"], "8.00")
        self.assertEqual((res.data["price_ending"]["kind"], res.data["price_ending"]["max"]), ("integer", "9"))
        self.assertIsNone(res.data["packing_cost"]["updated_by"])

    def test_owner_updates_several_keys(self):
        res = self.patch({"electricity_rate_per_kwh": "8.5", "profit_pct": 35, "lithophane_return_window_days": "10"})
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["electricity_rate_per_kwh"]["value"], "8.50")
        self.assertEqual(res.data["profit_pct"]["value"], "35.00")
        self.assertEqual(res.data["lithophane_return_window_days"]["value"], "10")
        self.assertEqual(res.data["profit_pct"]["updated_by"], "owner")
        row = AuditLog.objects.get(table_name="core_setting", row_id="electricity_rate_per_kwh")
        self.assertEqual((row.before_json, row.after_json), ({"value": "8.00"}, {"value": "8.50"}))
        self.assertEqual(row.actor, self.users["Owner"])
        # the same value again writes nothing
        self.patch({"electricity_rate_per_kwh": "8.50"})
        self.assertEqual(AuditLog.objects.filter(row_id="electricity_rate_per_kwh").count(), 1)
        # a value equal to the default is not stored when nothing was stored before
        self.patch({"gst_on_fees_pct": "18"})
        self.assertFalse(Setting.objects.filter(key="gst_on_fees_pct").exists())
        self.assertFalse(AuditLog.objects.filter(row_id="gst_on_fees_pct").exists())

    def test_bad_values_are_400_and_nothing_is_saved(self):
        res = self.patch({
            "packing_cost": "12", "colour_of_sky": "blue", "electricity_rate_per_kwh": "cheap",
            "channel_stock_buffer": "1.5", "gst_on_fees_pct": "101", "price_ending": True,
        })
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "validation_error"))
        self.assertEqual(set(res.data["error"]["fields"]), {
            "colour_of_sky", "electricity_rate_per_kwh", "channel_stock_buffer", "gst_on_fees_pct", "price_ending",
        })
        self.assertFalse(Setting.objects.exists())
        for big in ("1e999999999", "9" * 40):
            res = self.patch({"channel_stock_buffer": big})
            self.assertEqual(res.status_code, 400, big)
        res = self.patch({"packing_cost": "-0"})
        self.assertEqual(res.data["packing_cost"]["value"], "0.00")
        Setting.objects.all().delete()
        for body in ({}, [], "x"):
            self.assertEqual(self.client.patch(URL, body, format="json").status_code, 400, body)

    def test_other_roles_refused(self):
        for role in ("Production", "Packing", "Support"):
            self.client.force_authenticate(self.users[role])
            self.assertEqual(self.client.get(URL).status_code, 403, role)
            self.assertEqual(self.patch({"packing_cost": "1"}).status_code, 403, role)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(URL).status_code, 401)

    def test_new_rate_used_by_next_start_not_by_started_batch(self):
        from apps.production import services as production

        owner, printer, product = self.users["Owner"], make_printer(), make_product()
        started = production.start_batch(
            actor=owner, batch_id=production.plan_batch(actor=owner, printer=printer, product=product, qty_planned=2).pk
        )
        self.assertEqual(started.electricity_rate, Decimal("8.00"))
        self.assertEqual(self.patch({"electricity_rate_per_kwh": "10"}).status_code, 200)
        production.finish_batch(actor=owner, batch_id=started.pk, ended_at=started.started_at + timedelta(hours=2),
                                spools=[{"spool": make_spool(), "grams_used": Decimal("10")}])
        started.refresh_from_db()
        self.assertEqual(started.electricity_rate, Decimal("8.00"))  # its own snapshot
        nxt = production.plan_batch(actor=owner, printer=make_printer("A1-02"), product=product, qty_planned=1)
        self.assertEqual(production.start_batch(actor=owner, batch_id=nxt.pk).electricity_rate, Decimal("10.00"))
