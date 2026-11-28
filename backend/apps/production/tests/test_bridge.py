"""Printer connection details and the printer bridge API (docs/06 "Printer bridge")."""
from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from apps.catalog.models import Printer
from apps.catalog.secrets import decrypt_code, encrypt_code
from apps.core.tests.factories import make_printer, make_user
from apps.production.models import Bridge, PrinterLiveStatus

LAN = {"connection": "bambu_lan", "host": "192.168.1.40", "serial_no": "01P00A123456789", "access_code": "a1B2c3D4"}


def new_bridge(name="shop-pc"):
    out = StringIO()
    call_command("create_bridge", name, stdout=out)
    return out.getvalue().strip().splitlines()[-1]


class PrinterConnectionTests(APITestCase):
    def setUp(self):
        self.client.force_authenticate(make_user("owner"))
        self.printer = make_printer()

    def patch(self, body):
        return self.client.patch(f"/api/v1/printers/{self.printer.pk}/", body, format="json")

    def test_access_code_is_encrypted_and_never_returned(self):
        res = self.patch(LAN)
        self.assertEqual(res.status_code, 200, res.data)
        self.assertNotIn("access_code", res.data)
        self.assertNotIn("access_code_enc", res.data)
        self.assertTrue(res.data["access_code_set"])
        stored = Printer.objects.get(pk=self.printer.pk).access_code_enc
        self.assertNotIn("a1B2c3D4", stored)
        self.assertEqual(decrypt_code(stored), "a1B2c3D4")
        listed = self.client.get("/api/v1/printers/").data["results"][0]
        self.assertNotIn("a1B2c3D4", str(listed))
        self.assertFalse(self.patch({"access_code": ""}).data["access_code_set"])

    def test_lan_printer_needs_host_and_serial_and_a_valid_code(self):
        res = self.patch({"connection": "bambu_lan"})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(set(res.data["error"]["fields"]), {"host", "serial_no"})
        res = self.patch({**LAN, "access_code": "short"})
        self.assertEqual(list(res.data["error"]["fields"]), ["access_code"])

    def test_only_change_printer_may_set_the_connection(self):
        self.client.force_authenticate(make_user("maker", "Production"))
        self.assertEqual(self.patch(LAN).status_code, 403)
        printer = Printer.objects.get(pk=self.printer.pk)
        self.assertEqual((printer.connection, printer.access_code_enc), ("none", ""))

    def test_connection_changes_are_audited_without_the_code(self):
        from apps.core.models import AuditLog

        self.patch(LAN)
        row = AuditLog.objects.filter(table_name="catalog_printer", row_id=str(self.printer.pk)).latest("id")
        self.assertEqual((row.after_json["connection"], row.after_json["access_code_set"]), ("bambu_lan", True))
        self.assertNotIn("a1B2c3D4", str(row.after_json) + str(row.before_json))
        self.patch({"access_code": "Z9y8X7w6"})  # replaced: same "set" flag, still recorded
        row = AuditLog.objects.filter(table_name="catalog_printer", row_id=str(self.printer.pk)).latest("id")
        self.assertTrue(row.after_json["access_code_replaced"])
        count = AuditLog.objects.filter(table_name="catalog_printer").count()
        self.patch({"name": "Renamed"})  # not a connection change
        self.assertEqual(AuditLog.objects.filter(table_name="catalog_printer").count(), count)

    def test_a_bad_code_key_fails_the_system_check(self):
        from django.test import override_settings

        from apps.catalog.apps import check_printer_code_key

        with override_settings(PRINTER_CODE_KEY="not-a-fernet-key"):
            self.assertEqual([e.id for e in check_printer_code_key()], ["catalog.E001"])
        self.assertEqual(check_printer_code_key(), [])


class BridgeApiTests(APITestCase):
    def setUp(self):
        self.token = new_bridge()
        self.lan = make_printer("A1-01", connection="bambu_lan", host="192.168.1.40", serial_no="SN1")
        self.lan.access_code_enc = encrypt_code("a1B2c3D4")
        self.lan.save()
        make_printer("A1-02")  # not connected

    def as_bridge(self, token=None):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bridge {token or self.token}")

    def report(self, **over):
        return {"printer": self.lan.pk, "state": "printing", "reported_at": timezone.now().isoformat(),
                "job_name": "dino plate", "progress_pct": 42, "remaining_min": 61, "nozzle_temp": "220.0",
                "bed_temp": "65.0", "estimate_minutes": 120, "estimate_grams": {"1": "88.5"}, **over}

    def post(self, *reports):
        return self.client.post("/api/v1/bridge/status/", {"reports": list(reports)}, format="json")

    def test_bridge_reads_its_printers_with_the_code(self):
        self.as_bridge()
        res = self.client.get("/api/v1/bridge/printers/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data, [{"id": self.lan.pk, "code": "A1-01", "model": "", "host": "192.168.1.40",
                                     "serial_no": "SN1", "access_code": "a1B2c3D4"}])
        self.assertIsNotNone(Bridge.objects.get().last_seen_at)

    def test_status_is_stored_and_shown_as_live(self):
        self.as_bridge()
        res = self.post(self.report())
        self.assertEqual((res.status_code, res.data["applied"]), (200, 1))
        self.client.credentials()
        self.client.force_authenticate(make_user("maker", "Production"))
        live = self.client.get(f"/api/v1/printers/{self.lan.pk}/").data["live"]
        self.assertEqual((live["online"], live["state"], live["progress_pct"], live["job_name"]),
                         (True, "printing", 42, "dino plate"))
        self.assertEqual((live["nozzle_temp"], live["estimate_grams"]), ("220.0", {"1": "88.50"}))
        self.assertIsNone(self.client.get("/api/v1/printers/").data["results"][1]["live"])

    def test_plate_objects_are_stored_and_shown(self):
        from datetime import timedelta

        from apps.production.models import PrinterLiveStatus

        self.as_bridge()
        t = timezone.now() - timedelta(seconds=30)
        objects = [{"id": "101", "name": "DINO-01_Head"}, {"id": "102", "name": "DINO-01_Leg"}]
        res = self.post(self.report(reported_at=t.isoformat(), objects=objects, skipped_objects=["102", "102"]))
        self.assertEqual(res.status_code, 200, res.data)
        row = PrinterLiveStatus.objects.get()
        self.assertEqual((row.objects_on_plate, row.skipped_objects), (objects, ["102"]))
        self.client.credentials()
        self.client.force_authenticate(make_user("maker", "Production"))
        live = self.client.get(f"/api/v1/printers/{self.lan.pk}/").data["live"]
        self.assertEqual((live["objects"], live["skipped_objects"]), (objects, ["102"]))
        # a newer report replaces them; null (not read yet) and [] (none) stay apart
        self.client.force_authenticate(None)
        self.as_bridge()
        res = self.post(self.report(reported_at=(t + timedelta(seconds=10)).isoformat(), objects=None))
        self.assertEqual((res.status_code, res.data.get("applied")), (200, 1), res.data)
        row.refresh_from_db()
        self.assertEqual((row.objects_on_plate, row.skipped_objects), (None, []))
        self.post(self.report(reported_at=(t + timedelta(seconds=20)).isoformat(), objects=[]))
        row.refresh_from_db()
        self.assertEqual(row.objects_on_plate, [])
        # an older report never changes the plate
        res = self.post(self.report(reported_at=t.isoformat(), objects=objects, skipped_objects=["101"]))
        self.assertEqual(res.data["applied"], 0)
        row.refresh_from_db()
        self.assertEqual((row.objects_on_plate, row.skipped_objects), ([], []))

    def test_an_older_bridge_without_objects_still_works(self):
        from apps.production.models import PrinterLiveStatus

        self.as_bridge()
        self.assertEqual(self.post(self.report()).status_code, 200)
        row = PrinterLiveStatus.objects.get()
        self.assertEqual((row.objects_on_plate, row.skipped_objects), (None, []))

    def test_bad_objects_are_refused(self):
        self.as_bridge()
        cases = {
            "long name": {"objects": [{"id": "1", "name": "x" * 256}]},
            "too many": {"objects": [{"id": str(i), "name": "a"} for i in range(501)]},
            "no name": {"objects": [{"id": "1"}]},
            "long id": {"skipped_objects": ["9" * 65]},
            "too many skipped": {"skipped_objects": [str(i) for i in range(501)]},
            "not a list": {"objects": "Leg"},
        }
        for name, over in cases.items():
            with self.subTest(name):
                res = self.post(self.report(**over))
                self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "validation_error"))

    def test_printer_goes_offline_when_reports_stop(self):
        self.as_bridge()
        self.post(self.report())
        PrinterLiveStatus.objects.update(received_at=timezone.now() - timedelta(seconds=61))
        self.client.credentials()
        self.client.force_authenticate(make_user("owner"))
        live = self.client.get(f"/api/v1/printers/{self.lan.pk}/").data["live"]
        self.assertFalse(live["online"])

    def test_older_reports_are_skipped(self):
        self.as_bridge()
        now = timezone.now()
        self.post(self.report(progress_pct=50, reported_at=now.isoformat()))
        res = self.post(self.report(progress_pct=40, reported_at=(now - timedelta(seconds=5)).isoformat()))
        self.assertEqual(res.data["applied"], 0)
        self.assertEqual(PrinterLiveStatus.objects.get().progress_pct, 50)

    def test_a_report_from_the_future_is_refused_and_skipped_ones_keep_the_printer_online(self):
        self.as_bridge()
        res = self.post(self.report(reported_at=(timezone.now() + timedelta(minutes=10)).isoformat()))
        self.assertEqual(res.status_code, 400)
        now = timezone.now()
        self.post(self.report(reported_at=now.isoformat()))
        PrinterLiveStatus.objects.update(received_at=now - timedelta(seconds=90))
        self.assertEqual(self.post(self.report(reported_at=now.isoformat())).data["applied"], 0)
        self.assertGreater(PrinterLiveStatus.objects.get().received_at, now - timedelta(seconds=5))

    def test_unknown_or_unconnected_printer_stores_nothing(self):
        self.as_bridge()
        other = Printer.objects.get(code="A1-02")
        res = self.post(self.report(), self.report(printer=other.pk))
        self.assertEqual(res.status_code, 400)
        self.assertFalse(PrinterLiveStatus.objects.exists())

    def test_bad_values_and_too_many_reports_are_refused(self):
        self.as_bridge()
        self.assertEqual(self.post(self.report(progress_pct=101)).status_code, 400)
        self.assertEqual(self.post(self.report(state="melting")).status_code, 400)
        self.assertEqual(self.post(*[self.report()] * 51).status_code, 400)
        self.assertEqual(self.client.post("/api/v1/bridge/status/", {"reports": []}, format="json").status_code, 400)

    def test_tokens_work_only_where_they_belong(self):
        owner = make_user("owner")
        staff = Token.objects.create(user=owner)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {staff.key}")
        self.assertEqual(self.client.get("/api/v1/bridge/printers/").status_code, 401)
        self.assertEqual(self.post(self.report()).status_code, 401)
        self.as_bridge()
        for path in ("/api/v1/printers/", "/api/v1/batches/", "/api/v1/me/", "/api/v1/dashboard/"):
            self.assertEqual(self.client.get(path).status_code, 401, path)
        self.as_bridge("wrong-token")
        self.assertEqual(self.client.get("/api/v1/bridge/printers/").status_code, 401)
        self.client.credentials()
        self.assertEqual(self.client.get("/api/v1/bridge/printers/").status_code, 401)

    def test_rotate_and_deactivate(self):
        out = StringIO()
        call_command("create_bridge", "shop-pc", "--rotate", stdout=out)
        fresh = out.getvalue().strip().splitlines()[-1]
        self.as_bridge()
        self.assertEqual(self.client.get("/api/v1/bridge/printers/").status_code, 401)
        self.as_bridge(fresh)
        self.assertEqual(self.client.get("/api/v1/bridge/printers/").status_code, 200)
        call_command("create_bridge", "shop-pc", "--deactivate", stdout=StringIO())
        self.assertEqual(self.client.get("/api/v1/bridge/printers/").status_code, 401)
        call_command("create_bridge", "shop-pc", "--rotate", stdout=StringIO())  # rotating keeps it off
        self.assertFalse(Bridge.objects.get().active)
        call_command("create_bridge", "shop-pc", "--activate", stdout=StringIO())
        self.assertTrue(Bridge.objects.get().active)
        self.assertNotIn(fresh, Bridge.objects.get().token_hash)

    def test_printer_list_query_count_does_not_grow(self):
        self.as_bridge()
        self.post(self.report())
        self.client.credentials()
        self.client.force_authenticate(make_user("owner"))
        self.client.get("/api/v1/printers/")  # warm-up: permissions are cached on the user
        with CaptureQueriesContext(connection) as first:
            self.client.get("/api/v1/printers/")
        for i in range(3):
            p = make_printer(f"A1-1{i}", connection="bambu_lan", host="10.0.0.1", serial_no=f"S{i}")
            PrinterLiveStatus.objects.create(printer=p, state="idle", reported_at=timezone.now())
        with self.assertNumQueries(len(first.captured_queries)):
            self.client.get("/api/v1/printers/")
