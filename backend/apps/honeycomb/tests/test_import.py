"""import_honeycomb: the old app's frames, orders and files, once (docs/honeycomb.md "Import from the old app"; #252)."""
import io
import json
import shutil
import sqlite3
import tempfile
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core import storage
from apps.core.models import AuditLog, Setting
from apps.honeycomb import importer, services
from apps.honeycomb.models import FrameSize, HoneycombUnit
from apps.sales.models import Customer, SalesOrder

SCHEMA = """
CREATE TABLE studio_upload (id char(32) PRIMARY KEY, created datetime, original varchar(100),
    prepared varchar(100), consent bool);
CREATE TABLE studio_framesize (id integer PRIMARY KEY, name varchar(60), shape varchar(10), art_width real,
    art_height real, frame_width real, price integer NULL, allow_portrait bool, allow_landscape bool,
    is_active bool, sort_order integer);
CREATE TABLE studio_order (id integer PRIMARY KEY, number varchar(24) UNIQUE, created datetime, status varchar(12),
    upload_id char(32), frame_id integer NULL, frame_spec text, settings text, name varchar(120), phone varchar(20),
    email varchar(254), address text, notes text, admin_notes text, client_preview varchar(100),
    final_preview varchar(100), stl_package varchar(100), build_stats text);
"""
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
SPEC = {"label": "Medium", "shape": "rect", "orient": "portrait", "outer": [204.0, 249.0]}
STATUSES = ["new", "confirmed", "paid", "printing", "shipped", "done", "cancelled"]


class OldApp:
    """A copy of an old DATA_DIR: db.sqlite3 and private/ files."""

    def __init__(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "private").mkdir()
        self.db = sqlite3.connect(self.dir / "db.sqlite3")
        self.db.executescript(SCHEMA)
        self.db.executemany("INSERT INTO studio_framesize VALUES (?,?,?,?,?,?,?,?,?,?,?)", [
            (1, "Medium", "rect", 180, 225, 12, 1499, 1, 1, 1, 20),  # the seeded Medium rectangle
            (2, "Mini", "rect", 90, 110, 10, None, 1, 0, 1, 5),  # new here
            (3, "Large", "rect", 228, 290, 12, 2499, 1, 1, 0, 30),  # name taken by another size
            (4, "Huge", "rect", 300, 400, 12, 3999, 1, 1, 0, 40),  # the A1 cannot print it
        ])

    def file(self, rel, data=PNG):
        path = self.dir / "private" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return rel

    def order(self, n, status, *, frame=1, files=True, consent=1, phone="9876543210", name="Asha",
              address="12 MG Road, Kochi", created=None, notes=""):
        upload = f"{n:032x}"
        number = f"HC-20260101-{n:03d}"
        original = self.file(f"uploads/{upload}/photo.jpg", b"\xff\xd8jpeg") if files else ""
        prepared = self.file(f"uploads/{upload}/prepared.png") if files else ""
        self.db.execute("INSERT INTO studio_upload VALUES (?,?,?,?,?)",
                        (upload, "2026-01-01 10:00:00", original, prepared, consent))
        self.db.execute(
            "INSERT INTO studio_order VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (n, number, created or f"2026-01-{n:02d} 10:00:00", status, upload, frame, json.dumps(SPEC),
             json.dumps({"detail": 3, "orient": "portrait"}), name, phone, "", address, notes, "",
             self.file(f"orders/{number}/client.png") if files else "",
             self.file(f"orders/{number}/final.png") if files else "",
             self.file(f"orders/{number}/{number}.zip", b"PK\x03\x04zip") if files else "",
             json.dumps({"cells": 700, "keyholes": 2, "settings": {"detail": 3}})))
        self.db.commit()
        return number

    def close(self):
        self.db.close()
        shutil.rmtree(self.dir, ignore_errors=True)


class OwnStorage(TestCase):
    """Its own MEDIA_ROOT: parallel test processes each issue HC-0001, and the import clears that unit's folder."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = override_settings(MEDIA_ROOT=tmp.name, AWS_STORAGE_BUCKET="")
        override.enable()
        self.addCleanup(override.disable)
        self.old = OldApp()
        self.addCleanup(self.old.close)


class ImportTests(OwnStorage):

    def run_import(self, *args):
        out = io.StringIO()
        try:
            call_command("import_honeycomb", str(self.old.dir), *args, stdout=out)
        except CommandError as exc:
            raise CommandError(f"{exc}\n{out.getvalue()}") from exc  # the summary says why
        return out.getvalue()

    def test_every_status_maps_with_its_files_and_a_second_run_adds_nothing(self):
        numbers = {status: self.old.order(i + 1, status) for i, status in enumerate(STATUSES)}
        out = self.run_import()
        self.assertIn("Orders imported: 7", out)
        expected = {"new": ("new", "pending", "built"), "confirmed": ("in_production", "pending", "built"),
                    "paid": ("in_production", "paid", "built"), "printing": ("in_production", "paid", "printing"),
                    "shipped": ("shipped", "paid", "done"), "done": ("delivered", "paid", "done"),
                    "cancelled": ("cancelled", "pending", "cancelled")}
        for status, number in numbers.items():
            unit = HoneycombUnit.objects.select_related("order_item__order").get(legacy_number=number)
            order = unit.order_item.order
            self.assertEqual((order.status, order.payment_status, unit.status), expected[status], status)
            self.assertEqual((order.channel.code, order.channel_order_ref), ("whatsapp", number))
        paid = HoneycombUnit.objects.get(legacy_number=numbers["paid"])
        order = paid.order_item.order
        self.assertEqual((order.payment_method, order.payment_id, order.total), ("other", f"import:{numbers['paid']}",
                                                                               Decimal("1499.00")))
        self.assertEqual(timezone.localtime(order.placed_at).date().isoformat(), "2026-01-03")
        self.assertEqual(order.paid_at, order.placed_at)
        self.assertEqual(storage.read_bytes(paid.photo_key), b"\xff\xd8jpeg")
        self.assertTrue(paid.photo_key.startswith(f"honeycomb/{paid.unit_code}/photo"))
        self.assertTrue(all(storage.exists(k) for k in (paid.prepared_key, paid.client_preview_key,
                                                         paid.final_preview_key, paid.stl_zip_key)))
        self.assertEqual(paid.build_stats, {"cells": 700, "keyholes": 2})
        self.assertEqual((paid.frame_spec, paid.settings["detail"]), (SPEC, 3))
        self.assertIsNotNone(paid.consent_at)
        self.assertEqual(Customer.objects.filter(phone="9876543210").count(), 1)  # the same person throughout
        cancelled = HoneycombUnit.objects.get(legacy_number=numbers["cancelled"])
        self.assertEqual((cancelled.photo_key, cancelled.stl_zip_key), ("", ""))  # never copied
        self.assertIsNotNone(cancelled.photo_deleted_at)
        self.assertTrue(AuditLog.objects.filter(table_name="honeycomb_honeycombunit", action="create").exists())

        out = self.run_import()
        self.assertIn("Orders imported: 0", out)
        self.assertIn("Orders already imported: 7", out)
        self.assertEqual(HoneycombUnit.objects.count(), 7)
        self.assertEqual(SalesOrder.objects.count(), 7)

    def test_frames_are_matched_or_created_inactive_under_a_free_name(self):
        self.old.order(1, "new", frame=2)
        out = self.run_import()
        self.assertIn("Frames matched: 1 Medium (rect)", out)
        mini = FrameSize.objects.get(name="Mini")
        large = FrameSize.objects.get(name="Large (old)")
        self.assertEqual((mini.active, large.active, mini.allow_landscape), (False, False, False))
        self.assertEqual((large.art_width_mm, large.art_height_mm), (Decimal("228.0"), Decimal("290.0")))
        self.assertIn("Frame not created: Huge (rect): art_width_mm:", out)
        self.assertFalse(FrameSize.objects.filter(name__startswith="Huge").exists())
        self.assertEqual(FrameSize.objects.filter(name="Medium", shape="rect", style="honeycomb").count(), 1)
        # the Mini frame had no price: the order is at 0 and listed to check
        order = HoneycombUnit.objects.get().order_item.order
        self.assertEqual(order.total, Decimal("0.00"))
        self.assertIn("Rs 0 (the frame had no price)", out)
        out = self.run_import()
        self.assertEqual(FrameSize.objects.filter(name__startswith="Mini").count(), 1)  # matched the second time
        self.assertEqual(FrameSize.objects.filter(name__startswith="Large", style="honeycomb").count(), 2)
        self.assertIn("Large (rect)", out.split("Frames matched:")[1].split("\n")[0])
        self.assertNotIn("Frame not created: Large", out)

    def test_prices_include_gst_when_the_store_charges_it(self):
        Setting.objects.update_or_create(key="store_gst_pct", defaults={"value": "18"})
        self.old.order(1, "paid")
        self.run_import()
        order = HoneycombUnit.objects.get().order_item.order
        self.assertEqual(order.total, Decimal("1499.00"))
        self.assertEqual(order.gst_amount + order.subtotal, order.total)
        self.assertGreater(order.gst_amount, 0)

    def test_an_order_in_a_frame_that_cannot_be_made_still_comes_in(self):
        self.old.order(1, "done", frame=4)
        self.run_import()
        unit = HoneycombUnit.objects.get()
        self.assertEqual((unit.frame_spec, unit.order_item.product.sku), (SPEC, "HONEYCOMB"))
        self.assertEqual(unit.order_item.order.total, Decimal("3999.00"))

    def test_old_times_are_utc(self):
        # 20:00 UTC on 2 Jan is 01:30 IST on 3 Jan, the day the customer ordered
        self.old.order(1, "paid", created="2026-01-02 20:00:00")
        self.run_import()
        unit = HoneycombUnit.objects.get()
        placed = timezone.localtime(unit.order_item.order.placed_at)
        self.assertEqual((placed.date().isoformat(), placed.hour, placed.minute), ("2026-01-03", 1, 30))
        self.assertEqual(unit.consent_at, unit.order_item.order.placed_at)

    def test_paying_an_imported_new_order_makes_no_second_unit(self):
        from apps.core.tests.factories import make_user
        from apps.sales import services as sales

        self.old.order(1, "new")
        self.run_import()
        order = HoneycombUnit.objects.get().order_item.order
        with self.captureOnCommitCallbacks(execute=True):
            sales.record_manual_payment(actor=make_user(), order_id=order.pk, method="cash")
        self.assertEqual(HoneycombUnit.objects.count(), 1)
        order.refresh_from_db()
        self.assertEqual((order.status, order.payment_status), ("in_production", "paid"))

    def test_a_customer_is_reused_only_with_the_same_details_and_notes_are_kept(self):
        self.old.order(1, "done")
        self.old.order(2, "paid", address="4 Beach Road, Kollam", notes="White background please")
        out = self.run_import()
        self.assertEqual(Customer.objects.filter(phone="9876543210").count(), 2)
        second = HoneycombUnit.objects.get(legacy_number="HC-20260101-002").order_item.order
        self.assertEqual(second.customer.address_json, {"line1": "4 Beach Road, Kollam"})
        self.assertIn("HC-20260101-002: notes: White background please", out)
        self.assertTrue(AuditLog.objects.filter(table_name="sales_salesorder", row_id=str(second.pk),
                                                after_json__notes="White background please").exists())

    def test_a_dry_run_reports_an_order_the_real_run_would_refuse(self):
        from apps.sales.models import Channel
        from apps.sales import services as sales

        number = self.old.order(1, "paid")
        customer = Customer.objects.create(name="Someone", phone="1")
        product = FrameSize.objects.get(name="Medium", shape="rect", style="honeycomb").product
        sales.create_order(actor=None, channel=Channel.objects.get(code="whatsapp"), customer=customer,
                           channel_order_ref=number, items=[{"product": product, "qty": 1}])
        summary = importer.run(self.old.dir, dry_run=True)
        self.assertEqual([n for n, _ in summary.failed], [number])

    def test_a_missing_file_is_left_blank_and_listed(self):
        number = self.old.order(1, "paid")
        (self.old.dir / "private" / f"orders/{number}/{number}.zip").unlink()
        out = self.run_import()
        unit = HoneycombUnit.objects.get()
        self.assertEqual((unit.stl_zip_key, unit.status), ("", "awaiting_build"))
        self.assertIn(f"{number}: stl_zip (orders/{number}/{number}.zip)", out)

    def test_a_path_outside_private_is_never_read(self):
        number = self.old.order(1, "paid")
        (self.old.dir / "secret.txt").write_text("not a photo")
        self.old.db.execute("UPDATE studio_order SET stl_package = '../secret.txt' WHERE number = ?", (number,))
        self.old.db.commit()
        out = self.run_import()
        self.assertEqual(HoneycombUnit.objects.get().stl_zip_key, "")
        self.assertIn("stl_zip (../secret.txt)", out)

    def test_a_dry_run_writes_nothing(self):
        self.old.order(1, "paid", frame=2)
        out = self.run_import("--dry-run")
        self.assertIn("Dry run: nothing was written.", out)
        self.assertIn("Orders imported: 1", out)
        self.assertIn("Frames created (inactive): 2 Mini (rect), Large (old) (rect)", out)
        self.assertIn("Frame not created: Huge (rect)", out)
        self.assertFalse(FrameSize.objects.filter(name="Mini").exists())
        self.assertEqual((HoneycombUnit.objects.count(), SalesOrder.objects.count()), (0, 0))

    def test_one_bad_order_is_listed_and_the_others_still_come_in(self):
        self.old.order(1, "paid")
        self.old.order(2, "lost")
        with self.assertRaises(CommandError):
            self.run_import()
        self.assertEqual(HoneycombUnit.objects.count(), 1)
        summary = importer.run(self.old.dir)
        self.assertEqual([n for n, _ in summary.failed], ["HC-20260101-002"])
        self.assertIn("Unknown old status", summary.failed[0][1])
        self.assertEqual(SalesOrder.objects.count(), 1)  # the failed order left nothing behind

    def test_no_old_database_is_a_clear_error(self):
        with self.assertRaisesMessage(CommandError, "No db.sqlite3"):
            call_command("import_honeycomb", str(self.old.dir / "nowhere"), stdout=io.StringIO())


class ImportedPhotoRetentionTests(OwnStorage):

    def test_a_delivered_import_is_purged_once_the_window_from_the_import_is_over(self):
        from apps.fulfilment.services import _retention_window

        self.old.order(1, "done")
        self.old.order(2, "printing")
        importer.run(self.old.dir)
        window = _retention_window()
        delivered = HoneycombUnit.objects.get(status="done")
        self.assertEqual(services.purge_unit_photos(now=delivered.created_at + window - timedelta(minutes=1))["purged"],
                         0)
        self.assertEqual(services.purge_unit_photos(now=timezone.now() + window)["purged"], 1)
        delivered.refresh_from_db()
        self.assertIsNotNone(delivered.photo_deleted_at)
        self.assertIsNone(HoneycombUnit.objects.get(status="printing").photo_deleted_at)
