"""Printed parts on bills of materials: typed or read from a sliced .3mf, costed like a print (docs/05 "bom_line",
docs/06; #319)."""
import io
import tempfile
import zipfile
from decimal import Decimal
from unittest import mock
from urllib.parse import urlsplit

from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from rest_framework.test import APITestCase

from apps.catalog import bom, services
from apps.catalog.models import BomLine
from apps.catalog.tests.test_bom import litho_size
from apps.core import storage
from apps.core.exceptions import DomainError
from apps.core.models import AuditLog, Setting
from apps.core.tests.factories import make_printer, make_user
from apps.honeycomb.models import FrameSize
from apps.production.slice_totals import read_totals


def sliced(*plates) -> bytes:
    """A sliced .3mf whose slice_info has one plate per (seconds, [grams per filament])."""
    body = "".join(
        f'<plate><metadata key="index" value="{i}"/><metadata key="prediction" value="{seconds}"/>'
        + "".join(f'<filament id="{n}" type="PLA" used_g="{g}"/>' for n, g in enumerate(grams, 1)) + "</plate>"
        for i, (seconds, grams) in enumerate(plates, 1))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("Metadata/slice_info.config", f'<?xml version="1.0" encoding="UTF-8"?><config>{body}</config>')
        z.writestr("Metadata/plate_1.gcode", b"; gcode")
    return out.getvalue()


def price_setup():
    """docs/05 printer (6.00 an hour of wear, 100 W) on the seeded 8 / kWh tariff, filament 900 / kg:
    50 g and 120 min cost 45.00 + 1.60 + 12.00 = 58.60."""
    printer = make_printer("A1-09", watts=100, purchase_cost=Decimal("30000"), parts_budget=Decimal("6000"),
                           resale_value=Decimal("6000"), life_hours=5000)
    for key, value in {"store_pricing_printer": str(printer.pk), "lithophane_cost_per_kg": "900.00"}.items():
        Setting.objects.update_or_create(key=key, defaults={"value": value})
    return printer


class ReadTotalsTests(TestCase):
    def test_every_plate_and_filament_add_up(self):
        self.assertEqual(read_totals(sliced((3600, [20.5, 4.25]), (1860, [10]))), (91, 34.75))
        self.assertEqual(read_totals(sliced((60, [1]))), (1, 1.0))

    def test_no_estimate(self):
        for data in (b"not a zip", sliced((0, [5])), sliced((600, [])), sliced(("x", [5]))):
            with self.subTest(data[:20]):
                self.assertIsNone(read_totals(data))
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("3D/3dmodel.model", "<model/>")  # a project file that was never sliced
        self.assertIsNone(read_totals(out.getvalue()))


class PrintedPartServiceTests(TestCase):
    def setUp(self):
        price_setup()
        self.owner = make_user()
        self.size = litho_size()
        self.frame = FrameSize.objects.get(name="Small", shape="rect", style="honeycomb")

    def add(self, owner=None, **kw):
        args = {"name": "Front frame", "source": "typed", "grams": Decimal("50"), "minutes": 120} | kw
        return bom.add_printed(actor=self.owner, owner=owner or self.size, **args)

    def test_typed_part_is_costed_like_a_print(self):
        line = self.add()
        self.assertEqual(bom.printed_line_cost(line), Decimal("58.60"))
        # its own filament price: 50 g x 1200 / kg = 60.00
        own = self.add(name="Back cover", filament_cost_per_kg=Decimal("1200"))
        self.assertEqual(bom.printed_line_cost(own), Decimal("73.60"))
        waiting = self.add(name="Stand", source="file", grams=None, minutes=None)
        self.assertIsNone(bom.printed_line_cost(waiting))
        self.assertEqual(bom.printed_cost(self.size), Decimal("132.20"))  # the waiting part counts 0
        self.assertEqual(bom.components_cost(self.size), Decimal("0.00"))
        self.assertEqual(bom.printed_cost(self.frame), Decimal("0.00"))
        log = AuditLog.objects.filter(table_name="catalog_bomline", action="create").first()
        self.assertEqual((log.after_json["name"], log.after_json["grams"], log.after_json["minutes"]),
                         ("Front frame", "50.00", 120))

    def test_rules(self):
        self.add()
        cases = [({"name": "front  FRAME"}, "duplicate_part", ["name"]),
                 ({"name": "  "}, "validation_error", ["name"]),
                 ({"name": "x" * 81}, "validation_error", ["name"]),
                 ({"name": "Back", "minutes": None}, "validation_error", ["minutes"]),
                 ({"name": "Back", "grams": Decimal("-1")}, "validation_error", ["grams"]),
                 ({"name": "Back", "source": "scan"}, "validation_error", ["source"]),
                 # a file part takes no typed numbers
                 ({"name": "Back", "source": "file"}, "validation_error", ["source"])]
        for kw, code, fields in cases:
            with self.subTest(kw), self.assertRaises(DomainError) as ctx:
                self.add(**kw)
            self.assertEqual((ctx.exception.code, list(ctx.exception.fields)), (code, fields))
        # the same name on another list is fine
        self.add(owner=self.frame)

    def test_changes_and_switching_source(self):
        line = self.add()
        bom.update_line(actor=self.owner, owner=self.size, line_id=line.pk, name="Photo frame", minutes=90)
        line.refresh_from_db()
        self.assertEqual((line.name, line.grams, line.minutes, line.source), ("Photo frame", Decimal("50.00"), 90,
                                                                             "typed"))
        bom.update_line(actor=self.owner, owner=self.size, line_id=line.pk, source="file")
        line.refresh_from_db()
        self.assertEqual((line.source, line.grams, line.minutes), ("file", None, None))
        with self.assertRaises(DomainError) as ctx:
            bom.update_line(actor=self.owner, owner=self.size, line_id=line.pk, grams=10)
        self.assertEqual(list(ctx.exception.fields), ["minutes"])
        with self.assertRaises(DomainError) as ctx:
            bom.update_line(actor=self.owner, owner=self.size, line_id=line.pk, source="file", grams=10, minutes=5)
        self.assertEqual(list(ctx.exception.fields), ["source"])
        bom.update_line(actor=self.owner, owner=self.size, line_id=line.pk, grams=10, minutes=5)
        line.refresh_from_db()
        self.assertEqual((line.source, line.grams, line.minutes), ("typed", Decimal("10.00"), 5))
        with self.assertRaises(DomainError) as ctx:
            bom.update_line(actor=self.owner, owner=self.size, line_id=line.pk, qty=2)
        self.assertEqual(list(ctx.exception.fields), ["qty"])
        led = services.create_component(actor=None, name="LED strip", unit="m", unit_cost=Decimal("40"))
        component = bom.add_line(actor=self.owner, owner=self.size, component_id=led.pk, qty=1)
        with self.assertRaises(DomainError) as ctx:
            bom.update_line(actor=self.owner, owner=self.size, line_id=component.pk, name="LED")
        self.assertEqual(list(ctx.exception.fields), ["name"])
        log = AuditLog.objects.filter(table_name="catalog_bomline", action="update").first()
        self.assertEqual((log.before_json, log.after_json), ({"name": "Front frame", "minutes": 120},
                                                             {"name": "Photo frame", "minutes": 90}))

    def test_no_pricing_printer(self):
        line = self.add()
        Setting.objects.filter(key="store_pricing_printer").update(value="0")
        with self.assertRaises(DomainError) as ctx:
            bom.printed_line_cost(line)
        self.assertEqual(ctx.exception.code, "store_not_configured")

    def test_database_constraints(self):
        base = {"lithophane_size": self.size, "kind": "printed", "source": "typed", "grams": 1, "minutes": 1,
                "name": "Frame"}
        led = services.create_component(actor=None, name="LED strip", unit_cost=Decimal("40"))
        for change in ({"name": ""}, {"source": ""}, {"grams": None}, {"qty": 2}, {"component": led},
                       {"grams": -1}, {"kind": "component", "component": led}):
            with self.subTest(change), self.assertRaises(IntegrityError), transaction.atomic():
                BomLine.objects.create(**(base | change))
        BomLine.objects.create(**base)
        with self.assertRaises(IntegrityError), transaction.atomic():
            BomLine.objects.create(**(base | {"name": "FRAME"}))


class PrintedPartApiTests(APITestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = override_settings(MEDIA_ROOT=tmp.name, AWS_STORAGE_BUCKET="")
        override.enable()
        self.addCleanup(override.disable)
        price_setup()
        self.size = litho_size()
        self.frame = FrameSize.objects.get(name="Small", shape="rect", style="honeycomb")
        self.urls = (f"/api/v1/lithophane-sizes/{self.size.pk}/bom/",
                     f"/api/v1/honeycomb/frame-sizes/{self.frame.pk}/bom/")
        self.client.force_authenticate(make_user())

    def put(self, link, data):
        parts = urlsplit(link)
        return self.client.generic("PUT", f"{parts.path}?{parts.query}", data, content_type="model/3mf")

    def upload(self, url, line_id, data):
        """Ask for a link, PUT the file, confirm; the confirm answer."""
        with self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(f"{url}{line_id}/file/", {"content_type": "model/3mf"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(self.put(res.data["upload_url"], data).status_code, 200)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(f"{url}{line_id}/file/confirm/")

    def test_typed_part_with_costs_on_both_lists(self):
        led = services.create_component(actor=None, name="LED strip", unit="m", unit_cost=Decimal("40"))
        for url in self.urls:
            with self.subTest(url):
                self.client.post(url, {"component": led.pk, "qty": "0.5"}, format="json")
                res = self.client.post(url, {"kind": "printed", "name": "Front frame", "source": "typed",
                                             "grams": "50", "minutes": 120}, format="json")
                self.assertEqual(res.status_code, 201, res.data)
                part = res.data["lines"][1]
                self.assertEqual({k: part[k] for k in ("kind", "name", "source", "grams", "minutes", "has_file",
                                                       "filament_cost_per_kg", "line_cost")},
                                 {"kind": "printed", "name": "Front frame", "source": "typed", "grams": "50.00",
                                  "minutes": 120, "has_file": False, "filament_cost_per_kg": None,
                                  "line_cost": "58.60"})
                self.assertEqual((res.data["components_cost"], res.data["printed_cost"], res.data["total_cost"],
                                  res.data["cost_problem"]), ("20.00", "58.60", "78.60", None))
                res = self.client.patch(f"{url}{part['id']}/", {"filament_cost_per_kg": "1200"}, format="json")
                self.assertEqual((res.status_code, res.data["printed_cost"]), (200, "73.60"))
                res = self.client.patch(f"{url}{part['id']}/", {"filament_cost_per_kg": None}, format="json")
                self.assertEqual(res.data["printed_cost"], "58.60")
        res = self.client.post(self.urls[0], {"kind": "box"}, format="json")
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["kind"]))
        res = self.client.post(self.urls[0], {"kind": "printed", "name": "Back", "source": "typed"}, format="json")
        self.assertEqual((res.status_code, sorted(res.data["error"]["fields"])), (400, ["grams", "minutes"]))

    def test_sliced_file_fills_the_numbers(self):
        url = self.urls[0]
        res = self.client.post(url, {"kind": "printed", "name": "Frame", "source": "file"}, format="json")
        part = res.data["lines"][0]
        self.assertEqual((part["grams"], part["minutes"], part["line_cost"], res.data["printed_cost"]),
                         (None, None, None, "0.00"))
        done = self.upload(url, part["id"], sliced((3600, [30]), (3600, [20]), (600, [0])))
        self.assertEqual(done.status_code, 200, done.data)
        part = done.data["lines"][0]
        # 50 g and 120 min across two plates (a plate without filament is not counted): 58.60
        self.assertEqual((part["source"], part["grams"], part["minutes"], part["has_file"], part["line_cost"]),
                         ("file", "50.00", 120, True, "58.60"))
        line = BomLine.objects.get(pk=part["id"])
        first = line.sliced_3mf_key
        self.assertTrue(first.startswith(f"catalog/bom/{line.pk}/") and storage.exists(first))
        self.assertNotIn("sliced_3mf_key", part)
        # a new file replaces the numbers and the old file
        done = self.upload(url, part["id"], sliced((1800, [12.5])))
        self.assertEqual((done.data["lines"][0]["grams"], done.data["lines"][0]["minutes"]), ("12.50", 30))
        line.refresh_from_db()
        self.assertFalse(storage.exists(first))
        # typing numbers makes it typed and drops the file
        with self.captureOnCommitCallbacks(execute=True):
            res = self.client.patch(f"{url}{line.pk}/", {"grams": "8", "minutes": 20}, format="json")
        self.assertEqual((res.data["lines"][0]["source"], res.data["lines"][0]["has_file"]), ("typed", False))
        self.assertFalse(storage.exists(line.sliced_3mf_key))
        # removing a part deletes its file
        self.upload(url, line.pk, sliced((60, [1])))
        line.refresh_from_db()
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.delete(f"{url}{line.pk}/").status_code, 200)
        self.assertFalse(storage.exists(line.sliced_3mf_key))

    def test_refused_files(self):
        url = self.urls[1]
        res = self.client.post(url, {"kind": "printed", "name": "Hook", "source": "typed", "grams": "4",
                                     "minutes": 15}, format="json")
        line_id = res.data["lines"][0]["id"]
        res = self.client.post(f"{url}{line_id}/file/confirm/")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "no_pending_file"))
        res = self.client.post(f"{url}{line_id}/file/", {"content_type": "image/png"}, format="json")
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["content_type"]))
        self.client.post(f"{url}{line_id}/file/", {"content_type": "model/3mf"}, format="json")
        res = self.client.post(f"{url}{line_id}/file/confirm/")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "file_missing"))
        res = self.upload(url, line_id, b"PK not really a 3mf")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "no_estimate"))
        line = BomLine.objects.get(pk=line_id)
        self.assertEqual((line.source, line.grams, line.minutes), ("typed", Decimal("4.00"), 15))
        self.assertFalse(storage.exists(line.pending_3mf_key))
        with mock.patch.object(bom, "MAX_PART_FILE", 10):
            res = self.upload(url, line_id, sliced((60, [1])))
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "file_too_large"))
        res = self.upload(url, line_id, sliced((6000060, [5])))  # 100001 minutes
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "estimate_out_of_range"))
        line.refresh_from_db()
        self.assertEqual((line.grams, line.minutes), (Decimal("4.00"), 15))
        self.assertFalse(storage.exists(line.pending_3mf_key))
        # a component line takes no file
        led = services.create_component(actor=None, name="LED strip", unit_cost=Decimal("40"))
        res = self.client.post(url, {"component": led.pk, "qty": "1"}, format="json")
        component_id = next(l["id"] for l in res.data["lines"] if l["kind"] == "component")
        res = self.client.post(f"{url}{component_id}/file/", {"content_type": "model/3mf"}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "not_a_printed_part"))

    def test_cost_problem_without_a_pricing_printer(self):
        self.client.post(self.urls[0], {"kind": "printed", "name": "Frame", "source": "typed", "grams": "50",
                                        "minutes": 120}, format="json")
        Setting.objects.filter(key="store_pricing_printer").update(value="0")
        res = self.client.get(self.urls[0])
        self.assertEqual((res.data["lines"][0]["line_cost"], res.data["printed_cost"], res.data["total_cost"],
                          res.data["components_cost"]), (None, None, None, "0.00"))
        self.assertIn("printer", res.data["cost_problem"])

    def test_roles(self):
        res = self.client.post(self.urls[1], {"kind": "printed", "name": "Hook", "source": "typed", "grams": "4",
                                              "minutes": 15}, format="json")
        line_id = res.data["lines"][0]["id"]
        self.client.force_authenticate(make_user("pm", role="Production Manager"))
        res = self.client.get(self.urls[1])
        part = res.data["lines"][0]
        self.assertNotIn("line_cost", part)
        self.assertNotIn("filament_cost_per_kg", part)
        self.assertNotIn("printed_cost", res.data)
        # Production changes frame sizes, not lithophane sizes
        self.assertEqual(self.client.post(f"{self.urls[1]}{line_id}/file/", {"content_type": "model/3mf"},
                                          format="json").status_code, 200)
        self.assertEqual(self.client.post(self.urls[0], {"kind": "printed", "name": "Frame", "source": "file"},
                                          format="json").status_code, 403)
        # a filament price is a cost: setting it needs core.view_costs
        res = self.client.patch(f"{self.urls[1]}{line_id}/", {"filament_cost_per_kg": "0"}, format="json")
        self.assertEqual(res.status_code, 403)
        res = self.client.post(self.urls[1], {"kind": "printed", "name": "Cap", "source": "typed", "grams": "1",
                                              "minutes": 1, "filament_cost_per_kg": "0"}, format="json")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(self.client.patch(f"{self.urls[1]}{line_id}/", {"minutes": 20}, format="json").status_code,
                         200)
        self.client.force_authenticate(make_user("support", role="Support"))
        self.assertEqual(self.client.post(f"{self.urls[1]}{line_id}/file/confirm/").status_code, 403)
