"""Plate objects to part lines, and resolving unknown names (docs/04 "Batches follow the printer", #107)."""
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.catalog import services as catalog
from apps.catalog.models import PartAlias
from apps.core.exceptions import DomainError
from apps.core.tests.factories import make_printer, make_product, make_spool, make_user
from apps.production import services
from apps.production.models import Bridge, PrintRun
from apps.production.tests.test_lithophane_batches import LithophaneBatchFixture
from apps.sales.models import Channel, Customer

T0 = timezone.now().replace(microsecond=0) - timedelta(hours=8)
DINO_PLATE = ["DINO-01_Head", "DINO-01_Body", "DINO-01_Tail", "DINO-01_Leg", "DINO-01_Leg_2", "DINO-01_Leg_3",
              "DINO-01_Leg_4"]


class PlateFixture:
    def setUp(self):
        super().setUp()
        self.owner = make_user("owner")
        self.bridge = Bridge.objects.create(name="shop", token_hash="b" * 64)
        self.printer = make_printer("A1-01", connection="bambu_lan", host="10.0.0.5", serial_no="SN1")
        self.dino = make_product("DINO-01", name="Dino")
        self.parts = {name: catalog.create_part(actor=self.owner, product_id=self.dino.pk, name=name,
                                                qty_per_product=qty, weight_g=Decimal(w))
                      for name, qty, w in (("Head", 1, "20"), ("Body", 1, "30"), ("Tail", 1, "8"), ("Leg", 4, "5"))}
        self.spool = make_spool(grams=1000)
        self.batch = services.plan_batch(actor=self.owner, product=self.dino, qty_planned=10)
        services.assign_printer(actor=self.owner, printer_id=self.printer.pk, batch_id=self.batch.pk,
                                slot_spools={"1": self.spool.pk})
        self.minute = 0

    def report(self, state, names=DINO_PLATE, skipped=(), job="dino", progress=0, grams="90", objects=True):
        self.minute += 30
        services.record_statuses(bridge=self.bridge, reports=[{
            "printer": self.printer.pk, "state": state, "reported_at": T0 + timedelta(minutes=self.minute),
            "job_name": job, "job_file": f"{job}.3mf", "progress_pct": progress, "layer": None, "total_layers": None,
            "remaining_min": None, "nozzle_temp": None, "bed_temp": None, "error_code": "", "estimate_minutes": 60,
            "estimate_grams": {"1": Decimal(grams)} if grams else {},
            "objects": [{"id": str(100 + i), "name": n} for i, n in enumerate(names)] if objects else None,
            "skipped_objects": list(skipped)}])

    def print_plate(self, names=DINO_PLATE, skipped=(), job="dino"):
        self.report("printing", names, skipped, job=job)
        self.report("finished", names, skipped, job=job, progress=100)
        self.report("idle", names, job=job)
        return PrintRun.objects.filter(job_name=job).order_by("-id").first()

    def lines(self, run):
        return {(ln.part.name if ln.part else ln.object_name): (ln.qty_printed, ln.qty_skipped)
                for ln in run.lines.select_related("part")}


class RunLineTests(PlateFixture, TestCase):
    def test_a_dino_plate_gives_four_lines_and_is_printed(self):
        run = self.print_plate()
        self.assertEqual(run.status, "printed")
        self.assertEqual(self.lines(run), {"Head": (1, 0), "Body": (1, 0), "Tail": (1, 0), "Leg": (4, 0)})
        self.assertEqual(sum(ln.cost for ln in run.lines.all()), run.filament_cost + run.electricity_cost + run.wear_cost)
        self.assertEqual(run.objects_on_plate[0], {"id": "100", "name": "DINO-01_Head", "skipped": False})

    def test_a_skipped_leg_counts_as_skipped(self):
        run = self.print_plate(skipped=["104"])
        self.assertEqual(self.lines(run)["Leg"], (4, 1))

    def test_an_unknown_name_needs_review_and_is_remembered(self):
        names = DINO_PLATE[:-1] + ["dino_v3_wing"]
        run = self.print_plate(names)
        self.assertEqual((run.status, run.printer_report["unknown_objects"]), ("needs_review", ["dino_v3_wing"]))
        self.assertEqual(self.lines(run)["dino_v3_wing"], (1, 0))
        self.assertEqual(run.usages.count(), 1)  # the figures were fine: filament already taken
        run = services.resolve_run(actor=self.owner, run_id=run.pk, parts={"dino_v3_wing": self.parts["Leg"]})
        self.assertEqual(run.status, "printed")
        self.assertEqual(self.lines(run), {"Head": (1, 0), "Body": (1, 0), "Tail": (1, 0), "Leg": (4, 0)})
        self.assertNotIn("unknown_objects", run.printer_report)
        self.assertTrue(PartAlias.objects.filter(alias="dino_v3_wing").exists())
        nxt = self.print_plate(names, job="dino 2")
        self.assertEqual((nxt.status, self.lines(nxt)["Leg"]), ("printed", (4, 0)))

    def test_a_product_without_parts_counts_every_object(self):
        key = make_product("KEY-01", name="Keychain")
        batch = services.plan_batch(actor=self.owner, product=key, qty_planned=30)
        services.assign_printer(actor=self.owner, printer_id=self.printer.pk, batch_id=batch.pk,
                                slot_spools={"1": self.spool.pk})
        run = self.print_plate(["anything", "else", "at all"], skipped=["101"], job="keys")
        line = run.lines.get()
        self.assertEqual((run.status, line.implicit, line.qty_printed, line.qty_skipped), ("printed", True, 3, 1))

    def test_an_unknown_plate_needs_the_finish_form(self):
        self.report("printing", objects=False)
        self.report("finished", progress=100, objects=False)
        run = PrintRun.objects.get()
        self.assertEqual((run.status, run.printer_report["pending_reason"]), ("needs_review", "no_objects"))
        run = services.finish_run(actor=self.owner, run_id=run.pk, ended_at=run.ended_at, outcome="finished",
                                  spools=[], lines=[{"part": self.parts["Leg"], "qty_printed": 8}])
        self.assertEqual((run.status, self.lines(run)), ("printed", {"Leg": (8, 0)}))
        self.assertEqual(run.usages.count(), 1)  # the printer's grams were kept, not entered again

    def test_a_late_estimate_brings_the_objects(self):
        self.report("printing", grams=None, objects=False)
        self.report("finished", progress=100, grams=None, objects=False)
        run = PrintRun.objects.get()
        self.assertEqual(run.printer_report["pending_reason"], "no_estimate")
        self.report("finished", progress=100)  # the bridge read the file: estimate and objects
        run.refresh_from_db()
        self.assertEqual((run.status, self.lines(run)["Leg"]), ("printed", (4, 0)))
        self.assertEqual(run.usages.count(), 1)  # filament taken once

    def test_figures_and_names_both_missing(self):
        run_names = DINO_PLATE[:-1] + ["mystery"]
        self.report("printing", run_names)
        PrintRun.objects.update(slot_spools={})  # no spool said for filament 1
        self.report("finished", run_names, progress=100)
        run = PrintRun.objects.get()
        self.assertEqual((run.status, run.printer_report["pending_reason"], run.printer_report["unknown_objects"]),
                         ("needs_review", "spools_not_matched", ["mystery"]))
        run = services.resolve_run(actor=self.owner, run_id=run.pk, parts={"mystery": self.parts["Leg"]},
                                   remember=False)
        self.assertEqual(run.status, "needs_review")  # the figures still wait for the finish form
        self.assertFalse(PartAlias.objects.exists())
        run = services.finish_run(actor=self.owner, run_id=run.pk, ended_at=run.ended_at, outcome="finished",
                                  spools=[{"spool": self.spool, "grams_used": Decimal("90")}])
        self.assertEqual((run.status, self.lines(run)["Leg"]), ("printed", (4, 0)))  # the resolved lines are kept

    def test_resolve_errors(self):
        run = self.print_plate(DINO_PLATE[:-1] + ["mystery"])
        cat = make_product("CAT-01", name="Cat")
        whisker = catalog.create_part(actor=self.owner, product_id=cat.pk, name="Whisker", qty_per_product=6)
        for parts, code in (({"ghost": self.parts["Leg"]}, "unknown_object"), ({"mystery": whisker}, "unknown_part")):
            with self.subTest(code), self.assertRaises(DomainError) as err:
                services.resolve_run(actor=self.owner, run_id=run.pk, parts=parts)
            self.assertEqual((err.exception.code, err.exception.status_code), (code, 400))
        printed = self.print_plate(job="dino 3")
        with self.assertRaises(DomainError) as err:
            services.resolve_run(actor=self.owner, run_id=printed.pk, parts={"x": self.parts["Leg"]})
        self.assertEqual(err.exception.code, "wrong_status")


class RunLineFollowUps(PlateFixture, TestCase):
    """From the #107 review."""

    def lithophane_batch(self):
        helper = LithophaneBatchFixture()  # only its units() helper
        helper.owner, helper.whatsapp = self.owner, Channel.objects.get(code="whatsapp")
        helper.customer = Customer.objects.create(name="Anu")
        helper.litho = make_product("LTH-A5", name="Lithophane A5", tracking_level="unit")
        _, units = helper.units(2)
        batch = services.plan_batch(actor=self.owner, product=helper.litho, lithophane_units=[u.pk for u in units])
        services.assign_printer(actor=self.owner, printer_id=self.printer.pk, batch_id=batch.pk,
                                slot_spools={"1": self.spool.pk})
        return batch

    def test_a_lithophane_plate_counts_its_units_when_the_plate_is_unknown(self):
        self.lithophane_batch()
        for job, kwargs in (("litho 1", {"objects": False}), ("litho 2", {"names": []})):
            with self.subTest(job):
                self.report("printing", job=job, **kwargs)
                self.report("finished", job=job, progress=100, **kwargs)
                self.report("idle", job=job, **kwargs)
                run = PrintRun.objects.get(job_name=job)
                self.assertEqual((run.status, run.lines.get().qty_printed), ("printed", 2))

    def test_no_resolve_while_the_estimate_is_awaited(self):
        self.report("printing", DINO_PLATE[:-1] + ["wing"], grams=None)
        self.report("finished", DINO_PLATE[:-1] + ["wing"], progress=100, grams=None)
        run = PrintRun.objects.get()
        with self.assertRaises(DomainError) as err:
            services.resolve_run(actor=self.owner, run_id=run.pk, parts={"wing": self.parts["Leg"]})
        self.assertEqual(err.exception.code, "waiting_for_estimate")

    def test_the_finish_form_keeps_the_printers_grams_and_skipped_pieces(self):
        run = self.print_plate(DINO_PLATE[:-1] + ["mystery"], skipped=["104"])
        with self.assertRaises(DomainError) as err:
            services.finish_run(actor=self.owner, run_id=run.pk, ended_at=run.ended_at, outcome="finished",
                                spools=[{"spool": self.spool, "grams_used": Decimal("120")}],
                                lines=[{"part": self.parts["Leg"], "qty_printed": 4}])
        self.assertEqual(err.exception.code, "figures_already_taken")
        run = services.finish_run(actor=self.owner, run_id=run.pk, ended_at=run.ended_at, outcome="finished",
                                  spools=[], lines=[{"part": self.parts["Leg"], "qty_printed": 4},
                                                    {"part": self.parts["Tail"], "qty_printed": 1}])
        self.assertEqual(self.lines(run)["Leg"], (4, 1))  # the skipped Leg stays skipped
        self.assertEqual(run.usages.get().grams_used, Decimal("90.00"))

    def test_a_failed_plate_keeps_its_known_pieces(self):
        names = DINO_PLATE[:-1] + ["mystery"]
        self.report("printing", names)
        self.report("failed", names, progress=40)
        run = PrintRun.objects.get()
        run = services.finish_run(actor=self.owner, run_id=run.pk, ended_at=run.ended_at, outcome="failed", spools=[])
        self.assertEqual(self.lines(run), {"Head": (1, 0), "Body": (1, 0), "Tail": (1, 0), "Leg": (3, 0)})

    def test_remembering_a_name_that_still_means_an_old_part(self):
        tail = self.parts["Tail"]
        catalog.add_alias(actor=self.owner, part_id=tail.pk, alias="mystery")
        catalog.update_part(actor=self.owner, part_id=tail.pk, active=False)
        run = self.print_plate(["DINO-01_Head", "DINO-01_Body", "DINO-01_Leg", "mystery"])  # no Tail any more
        with self.assertRaises(DomainError) as err:
            services.resolve_run(actor=self.owner, run_id=run.pk, parts={"mystery": self.parts["Leg"]})
        self.assertEqual(err.exception.code, "duplicate_alias")
        run = services.resolve_run(actor=self.owner, run_id=run.pk, parts={"mystery": self.parts["Leg"]},
                                   remember=False)
        self.assertEqual(run.status, "printed")

    def test_runs_of_batch_level_batches_are_not_resolved(self):
        old = services.plan_batch(actor=self.owner, printer=make_printer("A1-09"), product=self.dino, qty_planned=1)
        services.start_batch(actor=self.owner, batch_id=old.pk)
        run = PrintRun.objects.get(batch=old)
        with self.assertRaises(DomainError) as err:
            services.resolve_run(actor=self.owner, run_id=run.pk, parts={"x": self.parts["Leg"]})
        self.assertEqual(err.exception.code, "batch_level_run")


class ResolveApiTests(PlateFixture, APITestCase):
    def test_errors_use_the_shared_shape(self):
        run = self.print_plate(DINO_PLATE[:-1] + ["mystery"])
        self.client.force_authenticate(self.owner)
        res = self.client.post(f"/api/v1/runs/{run.pk}/resolve/", {"parts": {"ghost": self.parts["Leg"].pk}},
                               format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "unknown_object"))

    def test_resolve_over_http(self):
        run = self.print_plate(DINO_PLATE[:-1] + ["mystery"])
        self.client.force_authenticate(make_user("maker", "Production"))
        res = self.client.post(f"/api/v1/runs/{run.pk}/resolve/", {"parts": {"mystery": self.parts["Leg"].pk}},
                               format="json")
        self.assertEqual((res.status_code, res.data["status"]), (200, "printed"), res.data)
        res = self.client.post(f"/api/v1/runs/{run.pk}/resolve/", {"parts": {}}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_packing_may_not_resolve(self):
        run = self.print_plate(DINO_PLATE[:-1] + ["mystery"])
        self.client.force_authenticate(make_user("packer", "Packing"))
        res = self.client.post(f"/api/v1/runs/{run.pk}/resolve/", {"parts": {"mystery": self.parts["Leg"].pk}},
                               format="json")
        self.assertEqual(res.status_code, 403)
