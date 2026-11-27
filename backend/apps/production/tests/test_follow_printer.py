"""Batches follow the printer: link the job, take the real start, finish from the printer's report.
QC stays with people, and only good units become stock (docs/04 "Batches follow the printer")."""
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework.test import APITestCase

from apps.catalog.models import Printer
from apps.core.models import AuditLog
from apps.core.tests.factories import make_printer, make_product, make_spool, make_user
from apps.inventory.models import StockLot
from apps.production import services
from apps.production.models import BatchSpoolUsage, Bridge, PrintBatch

T0 = timezone.now().replace(microsecond=0) - timedelta(hours=5)


class FollowPrinterTests(APITestCase):
    def setUp(self):
        self.owner = make_user("owner")
        self.bridge = Bridge.objects.create(name="shop", token_hash="x" * 64)
        self.printer = make_printer("A1-01", connection="bambu_lan", host="10.0.0.5", serial_no="SN1")
        self.product = make_product()
        self.spool = make_spool(grams=1000)
        self.batch = services.plan_batch(actor=self.owner, printer=self.printer, product=self.product, qty_planned=10)

    def start(self, slots=None):
        batch = services.start_batch(actor=self.owner, batch_id=self.batch.pk,
                                     slot_spools=slots if slots is not None else {"1": self.spool.pk})
        PrintBatch.objects.filter(pk=batch.pk).update(started_at=T0)  # Start pressed at T0
        return batch

    def report(self, minutes, state, **over):
        body = {"printer": self.printer.pk, "state": state, "reported_at": T0 + timedelta(minutes=minutes),
                "job_name": "dino plate", "job_file": "dino plate.3mf", "progress_pct": 0, "layer": None,
                "total_layers": None, "remaining_min": None, "nozzle_temp": None, "bed_temp": None, "error_code": "",
                "estimate_minutes": 120, "estimate_grams": {"1": Decimal("90.00")}}
        body.update(over)
        services.record_statuses(bridge=self.bridge, reports=[body])

    def batch_now(self):
        return PrintBatch.objects.get(pk=self.batch.pk)

    def test_job_is_linked_and_start_moves_to_the_real_start(self):
        self.start()
        self.report(-3, "printing", job_name="old job")  # from before Start was pressed: not linked
        batch = self.batch_now()
        self.assertEqual((batch.job_name, batch.started_at), ("", T0))
        self.report(4, "preparing")
        self.assertEqual(self.batch_now().started_at, T0 + timedelta(minutes=4))
        self.assertTrue(AuditLog.objects.filter(row_id=str(batch.pk), after_json__via="bridge").exists())

    def test_finished_job_finishes_the_batch_with_its_hours_and_grams(self):
        self.start()
        self.report(5, "preparing")
        self.report(60, "printing", progress_pct=42)
        self.report(125, "finished", progress_pct=100)
        batch = self.batch_now()
        self.assertEqual((batch.status, batch.finished_by), ("printed", "printer"))
        self.assertEqual(batch.ended_at, T0 + timedelta(minutes=125))
        self.assertEqual(batch.started_at, T0 + timedelta(minutes=5))
        self.assertEqual(self.spool.__class__.objects.get(pk=self.spool.pk).grams_left, Decimal("910.00"))
        self.assertEqual(batch.filament_cost, Decimal("81.00"))  # 90 g at 900 per kg
        # 2 hours at 100 W and the electricity rate setting (8.00 per kWh)
        self.assertEqual(batch.electricity_cost, Decimal("1.60"))
        self.assertEqual(batch.printer_report["hours"], "2.00")
        self.assertNotIn("pending_reason", batch.printer_report)
        self.assertEqual(Printer.objects.get(pk=self.printer.pk).status, "free")
        self.assertFalse(StockLot.objects.exists())  # nothing in stock before QC

    def test_failed_job_uses_its_progress_for_the_grams(self):
        self.start()
        self.report(5, "printing", progress_pct=10)
        self.report(50, "failed", progress_pct=40)
        batch = self.batch_now()
        self.assertEqual(batch.status, "printed")
        self.assertEqual(batch.printer_report["grams"], {"1": "36.00"})
        self.assertEqual(batch.printer_report["state"], "failed")

    def test_job_stopped_on_the_printer_ends_at_its_last_progress(self):
        self.start()
        self.report(5, "printing", progress_pct=25)
        self.report(30, "idle", progress_pct=0, job_name="", job_file="")
        batch = self.batch_now()
        self.assertEqual((batch.status, batch.printer_report["state"]), ("printed", "stopped"))
        self.assertEqual(batch.printer_report["grams"], {"1": "22.50"})

    def test_unmatched_spools_leave_the_batch_for_a_person(self):
        self.start()
        self.report(5, "printing")
        self.report(90, "finished", progress_pct=100, estimate_grams={"1": Decimal("50"), "2": Decimal("20")})
        batch = self.batch_now()
        self.assertEqual(batch.status, "printing")
        self.assertEqual(batch.printer_report["pending_reason"], "spools_not_matched")
        self.assertEqual(batch.printer_report["grams"], {"1": "50.00", "2": "20.00"})
        # the person confirms with the usual finish
        other = make_spool(grams=500)
        services.finish_batch(actor=self.owner, batch_id=batch.pk, ended_at=T0 + timedelta(minutes=90),
                              spools=[{"spool": self.spool, "grams_used": Decimal("50")},
                                      {"spool": other, "grams_used": Decimal("20")}])
        self.assertEqual(self.batch_now().finished_by, "manual")

    def test_two_filaments_mapped_to_spools_finish_on_their_own(self):
        other = make_spool(grams=500)
        self.start({"1": self.spool.pk, "2": other.pk})
        self.report(5, "printing")
        self.report(90, "finished", progress_pct=100, estimate_grams={"1": Decimal("50"), "2": Decimal("20")})
        self.assertEqual(self.batch_now().status, "printed")
        self.assertEqual(other.__class__.objects.get(pk=other.pk).grams_left, Decimal("480.00"))

    def test_one_spool_matches_one_filament_whatever_its_number(self):
        self.start({"3": self.spool.pk})
        self.report(5, "printing")
        self.report(90, "finished", estimate_grams={"1": Decimal("30")})
        self.assertEqual(self.batch_now().status, "printed")

    def test_no_estimate_waits_and_a_late_estimate_still_finishes(self):
        self.start()
        self.report(5, "printing", estimate_grams={})
        self.report(90, "finished", estimate_grams={})
        batch = self.batch_now()
        self.assertEqual((batch.status, batch.printer_report["pending_reason"]), ("printing", "no_estimate"))
        self.assertEqual(batch.printer_report["hours"], "1.42")  # the hours are still suggested
        audits = AuditLog.objects.filter(row_id=str(batch.pk)).count()
        for minute in (91, 92, 93):  # the printer keeps saying FINISH: nothing moves, no new audit rows
            self.report(minute, "finished", estimate_grams={})
        batch = self.batch_now()
        self.assertEqual((batch.printer_report["ended_at"], batch.printer_report["hours"]),
                         ((T0 + timedelta(minutes=90)).isoformat(), "1.42"))
        self.assertEqual(AuditLog.objects.filter(row_id=str(batch.pk)).count(), audits)
        self.report(95, "finished")  # the estimate arrived late
        batch = self.batch_now()
        self.assertEqual((batch.status, batch.ended_at), ("printed", T0 + timedelta(minutes=90)))

    def test_another_job_stopped_later_never_finishes_this_batch(self):
        self.start()
        self.report(5, "printing")
        self.report(90, "finished", estimate_grams={})  # waits: no estimate
        self.report(100, "printing", job_name="job B", job_file="b.3mf", progress_pct=30)
        self.report(110, "idle", job_name="", job_file="", progress_pct=0)
        batch = self.batch_now()
        self.assertEqual((batch.status, batch.printer_report["pending_reason"]), ("printing", "no_estimate"))

    def test_idle_after_a_different_job_is_not_this_batch_ending(self):
        self.start()
        self.report(5, "printing")
        self.report(10, "printing", job_name="job B", job_file="b.3mf", progress_pct=30)
        self.report(20, "idle", job_name="", job_file="", progress_pct=0)
        self.assertEqual(self.batch_now().status, "printing")
        self.assertEqual(self.batch_now().printer_report, {})

    def test_spool_too_low_waits_and_writes_nothing(self):
        small = make_spool(grams=10)
        self.start({"1": small.pk})
        self.report(5, "printing")
        self.report(90, "finished")
        batch = self.batch_now()
        self.assertEqual((batch.status, batch.printer_report["pending_reason"]), ("printing", "spool_too_low"))
        self.assertEqual(small.__class__.objects.get(pk=small.pk).grams_left, Decimal("10.00"))
        self.assertFalse(BatchSpoolUsage.objects.filter(batch=batch).exists())

    def test_a_second_job_is_not_linked_to_the_batch(self):
        self.start()
        self.report(5, "printing")
        self.report(10, "printing", job_name="other job", job_file="other.3mf")
        self.report(20, "finished", job_name="other job", job_file="other.3mf")
        batch = self.batch_now()
        self.assertEqual((batch.status, batch.job_name), ("printing", "dino plate"))

    def test_nothing_happens_without_a_printing_batch(self):
        self.report(5, "printing")
        self.report(90, "finished")
        self.assertEqual(self.batch_now().status, "planned")

    def test_qc_after_the_printer_finished_puts_only_good_units_in_stock(self):
        self.start()
        self.report(5, "printing")
        self.report(90, "finished")
        batch, lot = services.qc_batch(actor=self.owner, batch_id=self.batch.pk, qty_good=8, qty_rejected=2)
        self.assertEqual((lot.on_hand, batch.status), (8, "qc_done"))
        other = services.plan_batch(actor=self.owner, printer=self.printer, product=self.product, qty_planned=5)
        services.start_batch(actor=self.owner, batch_id=other.pk, slot_spools={"1": self.spool.pk})
        PrintBatch.objects.filter(pk=other.pk).update(started_at=T0 + timedelta(minutes=95))
        self.report(100, "printing", job_name="second")
        self.report(160, "failed", job_name="second", progress_pct=10)
        _, none = services.qc_batch(actor=self.owner, batch_id=other.pk, qty_good=0, qty_rejected=5)
        self.assertIsNone(none)
        self.assertEqual(StockLot.objects.count(), 1)


class StartWithSpoolsApiTests(APITestCase):
    def setUp(self):
        self.client.force_authenticate(make_user("maker", "Production"))
        owner = make_user("owner")
        self.spool = make_spool()
        self.batch = services.plan_batch(actor=owner, printer=make_printer(), product=make_product(), qty_planned=4)

    def start(self, body):
        return self.client.post(f"/api/v1/batches/{self.batch.pk}/start/", body, format="json")

    def test_start_stores_which_spool_feeds_each_filament(self):
        res = self.start({"spools": [{"slot": "1", "spool": self.spool.pk}]})
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["slot_spools"], {"1": self.spool.pk})
        self.assertEqual((res.data["finished_by"], res.data["printer_report"]), ("", {}))

    def test_start_without_spools_still_works(self):
        self.assertEqual(self.start({}).status_code, 200)

    def test_bad_spool_rows_are_refused(self):
        empty = make_spool(grams=0)
        for body in ({"spools": [{"slot": "1", "spool": self.spool.pk}, {"slot": "1", "spool": self.spool.pk}]},
                     {"spools": [{"slot": "x", "spool": self.spool.pk}]},
                     {"spools": [{"slot": "01", "spool": self.spool.pk}]},
                     {"spools": [{"slot": "1", "spool": empty.pk}]},
                     {"spools": [{"slot": "1", "spool": 99999}]}):
            with self.subTest(body=body):
                self.assertEqual(self.start(body).status_code, 400)
        self.assertEqual(PrintBatch.objects.get(pk=self.batch.pk).status, "planned")
