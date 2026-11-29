"""Print runs by hand (docs/04 "Plan, assign, print", step 3; docs/06 runs)."""
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.catalog import services as catalog
from apps.catalog.models import FilamentSpool, Printer
from apps.core.exceptions import DomainError
from apps.core.tests.factories import make_printer, make_product, make_spool, make_user
from apps.production import services
from apps.production.models import PrintBatch, PrintRun
from apps.production.tests.test_lithophane_batches import LithophaneBatchFixture


class DinoFixture:
    def setUp(self):
        super().setUp()
        self.owner = make_user("owner")
        self.dino = make_product("DINO-01", name="Dino")
        self.parts = {name: catalog.create_part(actor=self.owner, product_id=self.dino.pk, name=name,
                                                qty_per_product=qty, weight_g=Decimal(w))
                      for name, qty, w in (("Head", 1, "20"), ("Leg", 4, "5"))}
        self.a1, self.a2 = make_printer("A1-01"), make_printer("A1-02", watts=200)
        self.spool = make_spool(grams=1000, cost_per_kg="900.00")
        self.batch = services.plan_batch(actor=self.owner, product=self.dino, qty_planned=10)
        for p in (self.a1, self.a2):
            services.assign_printer(actor=self.owner, printer_id=p.pk, batch_id=self.batch.pk,
                                    slot_spools={"1": self.spool.pk})
        self.t0 = timezone.now().replace(microsecond=0) - timedelta(hours=6)

    def start(self, printer, at=None):
        return services.start_run(actor=self.owner, batch_id=self.batch.pk, printer_id=printer.pk,
                                  started_at=at or self.t0)

    def finish(self, run, hours=2, grams="60", outcome="finished", lines=None, qty=None):
        return services.finish_run(actor=self.owner, run_id=run.pk, ended_at=run.started_at + timedelta(hours=hours),
                                   outcome=outcome, spools=[{"spool": self.spool, "grams_used": Decimal(grams)}]
                                   if grams else [], lines=lines, qty=qty)

    def lines(self, heads=4, legs=8):
        return [{"part": self.parts["Head"], "qty_printed": heads}, {"part": self.parts["Leg"], "qty_printed": legs}]


class ManualRunTests(DinoFixture, TestCase):
    def test_two_runs_on_two_printers_each_with_its_own_cost_and_lines(self):
        r1, r2 = self.start(self.a1), self.start(self.a2)
        self.assertEqual(PrintBatch.objects.get(pk=self.batch.pk).status, "in_progress")
        self.assertEqual(Printer.objects.get(pk=self.a1.pk).status, "busy")
        self.assertEqual(r1.slot_spools, {"1": self.spool.pk})
        r1 = self.finish(r1, lines=self.lines(4, 8))
        r2 = self.finish(r2, hours=1, grams="30", lines=[{"part": self.parts["Leg"], "qty_printed": 12}])
        # 60 g x 0.90 = 54.00 + 2 h x 100 W x 8.00 = 1.60
        self.assertEqual((r1.filament_cost, r1.electricity_cost, r1.wear_cost), (Decimal("54.00"), Decimal("1.60"), 0))
        self.assertEqual((r2.filament_cost, r2.electricity_cost), (Decimal("27.00"), Decimal("1.60")))  # 200 W, 1 h
        head, leg = r1.lines.order_by("id")
        # weights 4 x 20 = 80 g and 8 x 5 = 40 g share 55.60
        self.assertEqual((head.cost, head.unit_cost, leg.cost, leg.unit_cost),
                         (Decimal("37.07"), Decimal("9.27"), Decimal("18.53"), Decimal("2.32")))
        self.assertEqual(head.cost + leg.cost, Decimal("55.60"))
        self.assertEqual((r1.status, r1.outcome, r1.finished_by), ("printed", "finished", "manual"))
        self.assertEqual(Printer.objects.get(pk=self.a1.pk).status, "free")
        self.assertEqual(FilamentSpool.objects.get(pk=self.spool.pk).grams_left, Decimal("910.00"))

    def test_a_failed_run_keeps_its_cost(self):
        run = self.finish(self.start(self.a1), hours=1, grams="20", outcome="failed")
        self.assertEqual((run.outcome, run.lines.count(), run.filament_cost), ("failed", 0, Decimal("18.00")))
        run2 = self.finish(self.start(self.a1, self.t0 + timedelta(hours=2)), hours=1, grams=None, outcome="failed",
                           lines=self.lines(1, 0))
        self.assertEqual(run2.lines.get(part=self.parts["Leg"]).cost, 0)  # no pieces, no share

    def test_cost_is_shared_by_pieces_without_weights(self):
        cat = make_product("CAT-01", name="Cat")
        ear = catalog.create_part(actor=self.owner, product_id=cat.pk, name="Ear", qty_per_product=2)
        body = catalog.create_part(actor=self.owner, product_id=cat.pk, name="Body", qty_per_product=1)
        batch = services.plan_batch(actor=self.owner, product=cat, qty_planned=1)
        printer = make_printer("A1-03")
        services.assign_printer(actor=self.owner, printer_id=printer.pk, batch_id=batch.pk)
        run = services.start_run(actor=self.owner, batch_id=batch.pk, printer_id=printer.pk, started_at=self.t0)
        run = services.finish_run(actor=self.owner, run_id=run.pk, ended_at=self.t0 + timedelta(hours=1),
                                  outcome="finished", spools=[{"spool": self.spool, "grams_used": Decimal("10")}],
                                  lines=[{"part": ear, "qty_printed": 2}, {"part": body, "qty_printed": 1}])
        ear_line, body_line = run.lines.order_by("id")
        self.assertEqual((ear_line.cost, body_line.cost), (Decimal("6.53"), Decimal("3.27")))  # 9.80 by 2 : 1

    def test_a_product_without_parts_takes_a_quantity(self):
        product = make_product("KEY-01", name="Keychain")
        batch = services.plan_batch(actor=self.owner, product=product, qty_planned=20)
        printer = make_printer("A1-04")
        services.assign_printer(actor=self.owner, printer_id=printer.pk, batch_id=batch.pk)
        run = services.start_run(actor=self.owner, batch_id=batch.pk, printer_id=printer.pk, started_at=self.t0)
        with self.assertRaises(DomainError) as err:
            services.finish_run(actor=self.owner, run_id=run.pk, ended_at=self.t0 + timedelta(hours=1),
                                outcome="finished", spools=[{"spool": self.spool, "grams_used": Decimal("5")}])
        self.assertEqual(err.exception.code, "qty_required")
        run = services.finish_run(actor=self.owner, run_id=run.pk, ended_at=self.t0 + timedelta(hours=1),
                                  outcome="finished", spools=[{"spool": self.spool, "grams_used": Decimal("5")}], qty=12)
        line = run.lines.get()
        self.assertEqual((line.implicit, line.part, line.qty_printed, line.cost), (True, None, 12, Decimal("5.30")))
        from apps.production.serializers import RunLineSerializer

        self.assertIsNone(RunLineSerializer(line).data["part_name"])  # the whole product

    def test_bad_lines_are_refused(self):
        cat = make_product("CAT-01", name="Cat")
        whisker = catalog.create_part(actor=self.owner, product_id=cat.pk, name="Whisker", qty_per_product=6)
        cases = {
            "unknown_part": [{"part": whisker, "qty_printed": 1}],
            "duplicate_part": [{"part": self.parts["Leg"], "qty_printed": 1}, {"part": self.parts["Leg"], "qty_printed": 2}],
            "lines_required": [],
        }
        run = self.start(self.a1)
        for code, lines in cases.items():
            with self.subTest(code), self.assertRaises(DomainError) as err:
                self.finish(run, lines=lines)
            self.assertEqual((err.exception.code, err.exception.status_code), (code, 400))
        with self.assertRaises(DomainError) as err:
            self.finish(run, qty=4)
        self.assertEqual(err.exception.code, "lines_required")
        self.assertEqual(PrintRun.objects.get(pk=run.pk).status, "printing")  # nothing changed

    def test_start_rules(self):
        other = services.plan_batch(actor=self.owner, product=self.dino, qty_planned=1)
        with self.assertRaises(DomainError) as err:
            services.start_run(actor=self.owner, batch_id=other.pk, printer_id=self.a1.pk)
        self.assertEqual(err.exception.code, "printer_not_assigned")
        self.start(self.a1)
        with self.assertRaises(DomainError) as err:
            self.start(self.a1)
        self.assertEqual(err.exception.code, "printer_busy")
        with self.assertRaises(DomainError) as err:
            self.start(self.a2, at=timezone.now() + timedelta(hours=1))
        self.assertEqual(err.exception.code, "bad_start_time")

    def test_spool_too_low_and_end_before_start(self):
        run = self.start(self.a1)
        with self.assertRaises(DomainError) as err:
            self.finish(run, grams="5000", lines=self.lines())
        self.assertEqual(err.exception.code, "spool_too_low")
        with self.assertRaises(DomainError) as err:
            self.finish(run, hours=-1, lines=self.lines())
        self.assertEqual(err.exception.code, "bad_end_time")
        self.assertEqual(FilamentSpool.objects.get(pk=self.spool.pk).grams_left, Decimal("1000.00"))

    def test_cancelling_the_only_run_returns_the_batch_to_planned_and_has_runs_blocks_cancel(self):
        run = self.start(self.a1)
        services.cancel_run(actor=self.owner, run_id=run.pk)
        self.assertEqual((PrintRun.objects.get(pk=run.pk).status, PrintBatch.objects.get(pk=self.batch.pk).status),
                         ("cancelled", "planned"))
        self.assertEqual(Printer.objects.get(pk=self.a1.pk).status, "free")
        self.finish(self.start(self.a1), lines=self.lines())
        with self.assertRaises(DomainError) as err:
            services.cancel_batch(actor=self.owner, batch_id=self.batch.pk)
        self.assertEqual(err.exception.code, "has_runs")
        with self.assertRaises(DomainError) as err:
            services.cancel_run(actor=self.owner, run_id=run.pk)
        self.assertEqual(err.exception.code, "wrong_status")


class RunReviewFollowUps(DinoFixture, TestCase):
    def test_runs_of_batch_level_batches_move_with_their_batch(self):
        old = services.plan_batch(actor=self.owner, printer=make_printer("A1-09"), product=self.dino, qty_planned=1)
        services.start_batch(actor=self.owner, batch_id=old.pk)
        run = PrintRun.objects.get(batch=old)
        for call in (lambda: self.finish(run, lines=self.lines()),
                     lambda: services.cancel_run(actor=self.owner, run_id=run.pk)):
            with self.subTest(call), self.assertRaises(DomainError) as err:
                call()
            self.assertEqual(err.exception.code, "batch_level_run")

    def test_the_split_never_goes_negative_and_adds_up(self):
        cat = make_product("CAT-01", name="Cat")
        parts = [catalog.create_part(actor=self.owner, product_id=cat.pk, name=f"P{i}", qty_per_product=1,
                                     weight_g=Decimal(w)) for i, w in enumerate(("3", "3", "3", "1"))]
        batch = services.plan_batch(actor=self.owner, product=cat, qty_planned=1)
        printer = make_printer("A1-08", watts=1)
        services.assign_printer(actor=self.owner, printer_id=printer.pk, batch_id=batch.pk)
        run = services.start_run(actor=self.owner, batch_id=batch.pk, printer_id=printer.pk, started_at=self.t0)
        spool = make_spool(grams=1000, cost_per_kg="1.00")
        run = services.finish_run(actor=self.owner, run_id=run.pk, ended_at=self.t0 + timedelta(minutes=1),
                                  outcome="failed", spools=[{"spool": spool, "grams_used": Decimal("50")}],
                                  lines=[{"part": p, "qty_printed": 1} for p in parts])
        costs = [ln.cost for ln in run.lines.order_by("id")]
        total = run.filament_cost + run.electricity_cost + run.wear_cost
        self.assertEqual(sum(costs), total)
        self.assertTrue(all(c >= 0 for c in costs))
        # 5 paise by 3:3:3:1 is 1.5 each and 0.5: whole paise 1, 1, 1, 0, and the 2 left go to the first heaviest
        self.assertEqual(costs, [Decimal("0.02"), Decimal("0.02"), Decimal("0.01"), Decimal("0")])

    def test_a_printer_in_maintenance_cannot_start_and_starts_cannot_overlap(self):
        Printer.objects.filter(pk=self.a2.pk).update(status="maintenance")
        with self.assertRaises(DomainError) as err:
            self.start(self.a2)
        self.assertEqual(err.exception.code, "printer_unavailable")
        self.finish(self.start(self.a1), lines=self.lines())  # t0 to t0 + 2 h
        with self.assertRaises(DomainError) as err:
            self.start(self.a1, at=self.t0 + timedelta(hours=1))
        self.assertEqual(err.exception.code, "bad_start_time")
        self.start(self.a1, at=self.t0 + timedelta(hours=2))

    def test_a_refused_spool_rolls_back_the_others(self):
        other = make_spool(grams=10)
        run = self.start(self.a1)
        with self.assertRaises(DomainError):
            services.finish_run(actor=self.owner, run_id=run.pk, ended_at=self.t0 + timedelta(hours=1),
                                outcome="finished", lines=self.lines(),
                                spools=[{"spool": self.spool, "grams_used": Decimal("50")},
                                        {"spool": other, "grams_used": Decimal("20")}])
        self.assertEqual(FilamentSpool.objects.get(pk=self.spool.pk).grams_left, Decimal("1000.00"))
        self.assertFalse(PrintRun.objects.get(pk=run.pk).usages.exists())

    def test_all_parts_inactive_is_a_clear_refusal(self):
        for part in self.parts.values():
            catalog.update_part(actor=self.owner, part_id=part.pk, active=False)
        with self.assertRaises(DomainError) as err:
            self.finish(self.start(self.a1), lines=[])
        self.assertEqual(err.exception.code, "no_active_parts")


class LithophaneRunTests(LithophaneBatchFixture, TestCase):
    def test_lithophane_units_print_on_the_first_run(self):
        t0 = timezone.now().replace(microsecond=0) - timedelta(hours=3)
        _, units = self.units(2)
        batch = services.plan_batch(actor=self.owner, product=self.litho, lithophane_units=[u.pk for u in units])
        printer = make_printer("A1-05")
        services.assign_printer(actor=self.owner, printer_id=printer.pk, batch_id=batch.pk)
        run = services.start_run(actor=self.owner, batch_id=batch.pk, printer_id=printer.pk, started_at=t0)
        self.assertEqual(sorted(batch.lithophane_units.values_list("status", flat=True)), ["printing", "printing"])
        run = services.finish_run(actor=self.owner, run_id=run.pk, ended_at=t0 + timedelta(hours=1),
                                  outcome="finished", spools=[{"spool": self.spool, "grams_used": Decimal("8")}])
        self.assertEqual(run.lines.get().qty_printed, 2)


class RunApiTests(DinoFixture, APITestCase):
    def test_start_finish_list_and_cancel_over_http(self):
        maker = make_user("maker", "Production")
        self.client.force_authenticate(maker)
        res = self.client.post(f"/api/v1/batches/{self.batch.pk}/runs/",
                               {"printer": self.a1.pk, "started_at": self.t0.isoformat()}, format="json")
        self.assertEqual((res.status_code, res.data["status"]), (201, "printing"))
        self.assertNotIn("filament_cost", res.data)  # no view_costs
        rid = res.data["id"]
        res = self.client.post(f"/api/v1/runs/{rid}/finish/", {
            "ended_at": (self.t0 + timedelta(hours=2)).isoformat(), "outcome": "finished",
            "spools": [{"spool_id": self.spool.pk, "grams_used": "60"}],
            "lines": [{"part": self.parts["Head"].pk, "qty_printed": 4}, {"part": self.parts["Leg"].pk, "qty_printed": 8}],
        }, format="json")
        self.assertEqual((res.status_code, res.data["status"], len(res.data["lines"])), (200, "printed", 2), res.data)
        self.assertEqual([r["id"] for r in self.client.get(f"/api/v1/runs/?batch={self.batch.pk}").data["results"]],
                         [rid])
        self.assertEqual(sorted(ln["part_name"] for ln in res.data["lines"]), ["Head", "Leg"])
        self.assertEqual(self.client.get("/api/v1/runs/?batch=x").data["results"], [])
        self.assertEqual(self.client.get(f"/api/v1/runs/{rid}/").data["outcome"], "finished")
        res = self.client.post(f"/api/v1/runs/{rid}/cancel/")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "wrong_status"))
        self.assertEqual(self.client.post("/api/v1/runs/999999/finish/", {"ended_at": self.t0.isoformat()},
                                          format="json").status_code, 404)

    def test_a_spool_listed_twice_is_400(self):
        run = self.start(self.a1)
        self.client.force_authenticate(self.owner)
        res = self.client.post(f"/api/v1/runs/{run.pk}/finish/", {
            "ended_at": (self.t0 + timedelta(hours=1)).isoformat(), "qty": 1,
            "spools": [{"spool_id": self.spool.pk, "grams_used": "5"}, {"spool_id": self.spool.pk, "grams_used": "5"}],
        }, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "validation_error"))
        self.assertIn("spools", res.data["error"]["fields"])

    def test_packing_may_not_touch_runs(self):
        run = self.start(self.a1)
        self.client.force_authenticate(make_user("packer", "Packing"))
        self.assertEqual(self.client.get("/api/v1/runs/").status_code, 403)
        self.assertEqual(self.client.post(f"/api/v1/runs/{run.pk}/cancel/").status_code, 403)
        self.assertEqual(self.client.post(f"/api/v1/batches/{self.batch.pk}/runs/", {"printer": self.a2.pk},
                                          format="json").status_code, 403)
