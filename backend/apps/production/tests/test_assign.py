"""Printers assigned to batches (docs/04 "Plan, assign, print", P1.8)."""
from unittest import mock

from django.db import IntegrityError
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.catalog.models import Printer
from apps.core.exceptions import DomainError
from apps.core.models import AuditLog
from apps.core.tests.factories import make_printer, make_product, make_spool, make_user
from apps.production import services
from apps.production.models import PrintBatch, PrinterAssignment, PrintRun


class AssignServiceTests(TestCase):
    def setUp(self):
        self.owner = make_user("owner")
        self.product = make_product("DINO-01", name="Dino")
        self.a1, self.a2 = make_printer("A1-01"), make_printer("A1-02")
        self.batch = services.plan_batch(actor=self.owner, product=self.product, qty_planned=10)

    def assign(self, printer, batch=None, slots=None):
        return services.assign_printer(actor=self.owner, printer_id=printer.pk, batch_id=(batch or self.batch).pk,
                                       slot_spools=slots)

    def refused(self, code, printer, batch=None):
        with self.assertRaises(DomainError) as err:
            self.assign(printer, batch)
        self.assertEqual(err.exception.code, code)

    def test_a_batch_without_a_printer_gets_the_new_number(self):
        today = timezone.localdate()
        self.assertIsNone(self.batch.printer)
        self.assertEqual(self.batch.batch_no, f"MSM-{today:%Y%m%d}-01")
        old = services.plan_batch(actor=self.owner, printer=self.a1, product=self.product, qty_planned=1)
        self.assertEqual(old.batch_no, f"MSM-{today:%Y%m%d}-P{self.a1.pk}-01")  # the batch-level path
        nxt = services.plan_batch(actor=self.owner, product=self.product, qty_planned=1)
        self.assertEqual(nxt.batch_no, f"MSM-{today:%Y%m%d}-02")  # the P..-01 number does not count

    def test_a_number_clash_is_retried(self):
        today = timezone.localdate()
        real = services.next_batch_no
        calls = []

        def first_taken(printer=None):
            calls.append(1)
            return f"MSM-{today:%Y%m%d}-01" if len(calls) == 1 else real(printer)

        with mock.patch.object(services, "next_batch_no", side_effect=first_taken):
            batch = services.plan_batch(actor=self.owner, product=self.product, qty_planned=1)
        self.assertEqual(batch.batch_no, f"MSM-{today:%Y%m%d}-02")

    def test_two_printers_for_one_batch_and_moving_one(self):
        spool = make_spool()
        self.assign(self.a1, slots={"1": spool.pk})
        self.assign(self.a2)
        self.assertEqual(sorted(self.batch.assignments.values_list("printer__code", flat=True)), ["A1-01", "A1-02"])
        self.assertEqual(PrinterAssignment.objects.get(printer=self.a1).slot_spools, {"1": spool.pk})
        other = services.plan_batch(actor=self.owner, product=self.product, qty_planned=2)
        self.assign(self.a1, other)
        self.assertEqual(PrinterAssignment.objects.get(printer=self.a1).batch, other)
        self.assertEqual(self.batch.assignments.count(), 1)
        rows = AuditLog.objects.filter(table_name="production_printerassignment", row_id=str(self.a1.pk))
        self.assertEqual([r.action for r in rows.order_by("id")], ["create", "update"])

    def test_unavailable_printers_are_refused(self):
        Printer.objects.filter(pk=self.a1.pk).update(status="maintenance")
        self.refused("printer_unavailable", self.a1)
        Printer.objects.filter(pk=self.a2.pk).update(active=False)
        self.refused("printer_unavailable", self.a2)

    def test_a_printer_printing_for_another_batch_is_busy(self):
        other = services.plan_batch(actor=self.owner, product=self.product, qty_planned=2)
        PrintRun.objects.create(batch=other, printer=self.a1, started_at=timezone.now())
        self.refused("printer_busy", self.a1)
        # the old path: printing a batch planned on the printer
        old = services.plan_batch(actor=self.owner, printer=self.a2, product=self.product, qty_planned=1)
        services.start_batch(actor=self.owner, batch_id=old.pk)
        self.refused("printer_busy", self.a2)

    def test_closed_cancelled_and_old_style_batches_take_no_printers(self):
        PrintBatch.objects.filter(pk=self.batch.pk).update(status="closed")
        self.refused("wrong_status", self.a1)
        old = services.plan_batch(actor=self.owner, printer=self.a2, product=self.product, qty_planned=1)
        self.refused("wrong_status", self.a1, old)

    def test_cancel_and_unassign_free_the_printers(self):
        self.assign(self.a1)
        self.assign(self.a2)
        services.unassign_printer(actor=self.owner, printer_id=self.a2.pk)
        self.assertFalse(PrinterAssignment.objects.filter(printer=self.a2).exists())
        services.unassign_printer(actor=self.owner, printer_id=self.a2.pk)  # nothing to do
        services.cancel_batch(actor=self.owner, batch_id=self.batch.pk)
        self.assertFalse(PrinterAssignment.objects.exists())

    def test_an_assigned_printer_cannot_start_an_old_style_batch(self):
        old = services.plan_batch(actor=self.owner, printer=self.a1, product=self.product, qty_planned=1)
        self.assign(self.a1)
        with self.assertRaises(DomainError) as err:
            services.start_batch(actor=self.owner, batch_id=old.pk)
        self.assertEqual(err.exception.code, "printer_busy")

    def test_the_old_start_refuses_a_batch_without_a_printer(self):
        for call in (lambda: services.start_batch(actor=self.owner, batch_id=self.batch.pk),
                     lambda: services.finish_batch(actor=self.owner, batch_id=self.batch.pk,
                                                   ended_at=timezone.now(), spools=[])):
            with self.subTest(call), self.assertRaises(DomainError) as err:
                call()
            self.assertEqual(err.exception.code, "no_printer")

    def test_missing_printer_or_batch_is_404(self):
        for kwargs in ({"printer_id": 999999, "batch_id": self.batch.pk}, {"printer_id": self.a1.pk, "batch_id": 999999}):
            with self.subTest(kwargs), self.assertRaises(DomainError) as err:
                services.assign_printer(actor=self.owner, **kwargs)
            self.assertEqual(err.exception.status_code, 404)

    def test_the_database_keeps_one_batch_per_printer(self):
        self.assign(self.a1)
        other = services.plan_batch(actor=self.owner, product=self.product, qty_planned=2)
        with self.assertRaises(IntegrityError):
            PrinterAssignment.objects.create(printer=self.a1, batch=other)


class AssignApiTests(APITestCase):
    def setUp(self):
        self.maker = make_user("maker", "Production")
        self.product, self.printer, self.spool = make_product(), make_printer(), make_spool()

    def test_plan_assign_and_unassign_over_http(self):
        self.client.force_authenticate(self.maker)
        res = self.client.post("/api/v1/batches/", {"product": self.product.pk, "qty_planned": 20}, format="json")
        self.assertEqual((res.status_code, res.data["printer"], res.data["assignments"]), (201, None, []))
        bid = res.data["id"]
        res = self.client.post(f"/api/v1/batches/{bid}/assign-printer/",
                               {"printer": self.printer.pk, "spools": [{"slot": "1", "spool": self.spool.pk}]},
                               format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual([(a["printer_code"], a["slot_spools"]) for a in res.data["assignments"]],
                         [("A1-01", {"1": self.spool.pk})])
        printer = self.client.get(f"/api/v1/printers/{self.printer.pk}/").data
        self.assertEqual(printer["assignment"], {"batch": bid, "batch_no": res.data["batch_no"]})
        res = self.client.post(f"/api/v1/printers/{self.printer.pk}/unassign/")
        self.assertEqual((res.status_code, res.data["assignment"]), (200, None))

    def test_errors_use_the_shared_shape(self):
        self.client.force_authenticate(self.maker)
        batch = services.plan_batch(actor=self.maker, product=self.product, qty_planned=2)
        Printer.objects.filter(pk=self.printer.pk).update(status="maintenance")
        res = self.client.post(f"/api/v1/batches/{batch.pk}/assign-printer/", {"printer": self.printer.pk},
                               format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "printer_unavailable"))
        res = self.client.post(f"/api/v1/batches/{batch.pk}/assign-printer/",
                               {"printer": self.printer.pk, "spools": [{"slot": "1", "spool": self.spool.pk},
                                                                       {"slot": "1", "spool": self.spool.pk}]},
                               format="json")
        self.assertEqual(res.status_code, 400)
        res = self.client.post(f"/api/v1/batches/{batch.pk}/start/")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "no_printer"))

    def test_a_status_filter_does_not_break_the_answer(self):
        self.client.force_authenticate(self.maker)
        batch = services.plan_batch(actor=self.maker, product=self.product, qty_planned=2)
        res = self.client.post(f"/api/v1/batches/{batch.pk}/assign-printer/?status=closed",
                               {"printer": self.printer.pk}, format="json")
        self.assertEqual(res.status_code, 200)

    def test_deactivating_a_printer_unassigns_it(self):
        owner = make_user("boss")
        batch = services.plan_batch(actor=owner, product=self.product, qty_planned=2)
        services.assign_printer(actor=owner, printer_id=self.printer.pk, batch_id=batch.pk)
        self.client.force_authenticate(owner)
        res = self.client.patch(f"/api/v1/printers/{self.printer.pk}/", {"active": False}, format="json")
        self.assertEqual((res.status_code, PrinterAssignment.objects.exists()), (200, False))
        row = AuditLog.objects.filter(table_name="production_printerassignment", action="delete").get()
        self.assertEqual(row.after_json, {"reason": "printer deactivated"})

    def test_packing_may_not_assign(self):
        batch = services.plan_batch(actor=self.maker, product=self.product, qty_planned=2)
        self.client.force_authenticate(make_user("packer", "Packing"))
        res = self.client.post(f"/api/v1/batches/{batch.pk}/assign-printer/", {"printer": self.printer.pk},
                               format="json")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(self.client.post(f"/api/v1/printers/{self.printer.pk}/unassign/").status_code, 403)
