from decimal import Decimal

from unittest import mock

from django.test import TestCase
from rest_framework.test import APITestCase

from apps.core.exceptions import DomainError
from apps.core.tests.factories import finished_batch_lot, make_printer, make_product, make_spool, make_user
from apps.fulfilment.models import LithophaneUnit
from apps.inventory.models import StockMovement
from apps.inventory.services import find_mismatches
from apps.sales import services as sales
from apps.sales.models import Channel, Customer, SalesOrder


class LithophaneConfirmTests(TestCase):
    def setUp(self):
        self.owner = make_user()
        self.whatsapp = Channel.objects.get(code="whatsapp")
        self.customer = Customer.objects.create(name="Anu")
        self.litho = make_product("LTH-A5", name="Lithophane A5", tracking_level="unit", base_price=Decimal("899"))
        self.dino = make_product("DSK-001")
        finished_batch_lot(self.owner, self.dino, make_printer(), make_spool(), qty=9, good=9)

    def order(self, *lines):
        return sales.create_order(
            actor=self.owner, channel=self.whatsapp, customer=self.customer,
            items=[{"product": p, "qty": q} for p, q in lines],
        )

    def confirm(self, order):
        return sales.confirm_order(actor=self.owner, order_id=order.pk)

    def test_lithophane_item_makes_units_without_stock(self):
        order = self.confirm(self.order((self.litho, 2)))
        self.assertEqual(order.status, SalesOrder.Status.IN_PRODUCTION)
        units = LithophaneUnit.objects.order_by("unit_code")
        self.assertEqual(list(units.values_list("unit_code", "status")),
                         [("LP-0001", "awaiting_photo"), ("LP-0002", "awaiting_photo")])
        self.assertFalse(StockMovement.objects.filter(movement_type="reserve").exists())

    def test_codes_continue_after_the_highest(self):
        self.confirm(self.order((self.litho, 1)))
        LithophaneUnit.objects.filter(unit_code="LP-0001").update(unit_code="LP-0107")
        self.confirm(self.order((self.litho, 1)))
        self.assertTrue(LithophaneUnit.objects.filter(unit_code="LP-0108").exists())

    def test_mixed_order_reserves_batch_item_and_creates_units(self):
        order = self.confirm(self.order((self.dino, 2), (self.litho, 1)))
        self.assertEqual(order.status, SalesOrder.Status.IN_PRODUCTION)
        self.assertEqual(order.items.get(product=self.dino).reservations.get().qty, 2)
        self.assertEqual(order.items.get(product=self.litho).lithophane_units.count(), 1)
        self.assertEqual(find_mismatches(), [])

    def test_ready_when_every_unit_passed_qc(self):
        order = self.confirm(self.order((self.dino, 1), (self.litho, 2)))
        LithophaneUnit.objects.update(status="qc_done", approved_at=order.created_at)
        order.refresh_from_db()
        self.assertEqual(sales.refresh_order_status(order).status, SalesOrder.Status.READY)

    def test_not_ready_while_one_unit_is_missing(self):
        order = self.confirm(self.order((self.litho, 2)))
        unit = LithophaneUnit.objects.first()
        LithophaneUnit.objects.filter(pk=unit.pk).update(status="qc_done", approved_at=order.created_at)
        order.refresh_from_db()
        self.assertEqual(sales.refresh_order_status(order).status, SalesOrder.Status.IN_PRODUCTION)

    def test_cancel_refused_once_a_unit_is_printing(self):
        order = self.confirm(self.order((self.dino, 1), (self.litho, 1)))
        LithophaneUnit.objects.update(status="printing", approved_at=order.created_at)
        with self.assertRaises(DomainError) as ctx:
            sales.cancel_order(actor=self.owner, order_id=order.pk)
        self.assertEqual((ctx.exception.code, ctx.exception.fields), ("units_in_production", {"units": 1}))
        order.refresh_from_db()
        self.assertEqual(order.status, SalesOrder.Status.IN_PRODUCTION)

    def test_cancel_allowed_before_printing(self):
        order = self.confirm(self.order((self.dino, 1), (self.litho, 1)))
        self.assertEqual(sales.cancel_order(actor=self.owner, order_id=order.pk).status, "cancelled")
        self.assertEqual(find_mismatches(), [])


class UnitCodeTests(LithophaneConfirmTests):
    def test_clash_is_retried_with_the_next_code(self):
        from apps.fulfilment import services as fulfilment

        first = self.confirm(self.order((self.litho, 1)))
        self.assertEqual(first.items.get().lithophane_units.get().unit_code, "LP-0001")
        # a concurrent order took LP-0002 between our read and our insert
        LithophaneUnit.objects.create(order_item=first.items.get(), unit_code="LP-0002")
        real = fulfilment.next_unit_code
        with mock.patch.object(fulfilment, "next_unit_code", side_effect=["LP-0002", real()]):
            order = self.confirm(self.order((self.litho, 1)))
        self.assertEqual(order.items.get().lithophane_units.get().unit_code, "LP-0003")

    def test_no_free_code_after_retries(self):
        from apps.fulfilment import services as fulfilment

        self.confirm(self.order((self.litho, 1)))
        with mock.patch.object(fulfilment, "next_unit_code", return_value="LP-0001"):
            with self.assertRaises(DomainError) as ctx:
                self.confirm(self.order((self.litho, 1)))
        self.assertEqual(ctx.exception.code, "unit_code_unavailable")

    def test_one_audit_row_per_unit(self):
        from apps.core.models import AuditLog

        self.confirm(self.order((self.litho, 2)))
        rows = AuditLog.objects.filter(table_name="fulfilment_lithophaneunit", action="create")
        self.assertEqual(sorted(rows.values_list("row_id", flat=True)),
                         sorted(str(pk) for pk in LithophaneUnit.objects.values_list("pk", flat=True)))


class LithophaneOrderApiTests(APITestCase):
    def setUp(self):
        self.owner = make_user()
        self.litho = make_product("LTH-A5", name="Lithophane A5", tracking_level="unit")
        self.client.force_authenticate(self.owner)
        res = self.client.post("/api/v1/orders/", {
            "channel": Channel.objects.get(code="whatsapp").pk,
            "customer": Customer.objects.create(name="Anu").pk,
            "items": [{"product": self.litho.pk, "qty": 2, "unit_price": "899.00"}],
        }, format="json")
        self.oid = res.data["id"]

    def test_confirm_puts_order_in_production_and_cancel_is_refused_once_printing(self):
        res = self.client.post(f"/api/v1/orders/{self.oid}/confirm/")
        self.assertEqual((res.status_code, res.data["status"]), (200, "in_production"))
        LithophaneUnit.objects.filter(unit_code="LP-0001").update(status="printing", approved_at=res.data["placed_at"])
        res = self.client.post(f"/api/v1/orders/{self.oid}/cancel/")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "units_in_production"))
        self.assertEqual(res.data["error"]["fields"], {"units": 1})


class LithophaneApiTests(APITestCase):
    def setUp(self):
        import tempfile

        from django.test import override_settings

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = override_settings(MEDIA_ROOT=tmp.name, AWS_STORAGE_BUCKET="")
        override.enable()
        self.addCleanup(override.disable)
        self.users = {r: make_user(r.lower(), r) for r in ("Owner", "Production", "Packing", "Support")}
        litho = make_product("LTH-A5", name="Lithophane A5", tracking_level="unit")
        order = sales.create_order(
            actor=self.users["Owner"], channel=Channel.objects.get(code="whatsapp"),
            customer=Customer.objects.create(name="Anu"), items=[{"product": litho, "qty": 1}],
        )
        self.order = sales.confirm_order(actor=self.users["Owner"], order_id=order.pk)
        self.unit = LithophaneUnit.objects.get()
        self.url = f"/api/v1/lithophane/{self.unit.pk}/"
        self.consent = "2026-11-18T10:00:00Z"

    def as_(self, role):
        self.client.force_authenticate(self.users[role])

    def post(self, role, action, body=None):
        self.as_(role)
        return self.client.post(f"{self.url}{action}/", body or {}, format="json")

    def photo(self, role="Support", **kw):
        return self.post(role, "photo", {"consent_at": self.consent, "content_type": "image/jpeg", "size": "A5", **kw})

    def test_full_path_photo_preview_approve(self):
        res = self.photo()
        self.assertEqual((res.status_code, res.data["status"], res.data["has_photo"]), (200, "awaiting_photo", True))
        self.client.force_authenticate(None)  # the upload link itself is the permission
        self.assertEqual(self.client.put(res.data["upload_url"], data=b"JPEG", content_type="image/jpeg").status_code, 200)

        res = self.post("Support", "preview", {"content_type": "image/png"})
        self.assertEqual((res.status_code, res.data["status"]), (200, "preview_sent"))
        self.client.force_authenticate(None)
        self.assertEqual(self.client.put(res.data["upload_url"], data=b"PNG", content_type="image/png").status_code, 200)
        res = self.post("Owner", "approve")
        self.assertEqual((res.status_code, res.data["status"]), (200, "approved"))
        self.unit.refresh_from_db()
        self.assertIsNotNone(self.unit.approved_at)
        self.assertEqual((self.unit.photo_key, self.unit.preview_key, self.unit.size),
                         (f"lithophane/{self.unit.unit_code}/photo.jpg", f"lithophane/{self.unit.unit_code}/preview.png", "A5"))

        self.as_("Production")
        detail = self.client.get(self.url).data
        for key in ("photo_key", "preview_key"):
            self.assertNotIn(key, detail)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(detail["photo_url"]).content, b"JPEG")

    def test_photo_needs_consent_not_in_the_future_and_an_image(self):
        for body in ({"content_type": "image/jpeg"},
                     {"consent_at": "2099-01-01T00:00:00Z", "content_type": "image/jpeg"},
                     {"consent_at": self.consent, "content_type": "application/pdf"}):
            res = self.post("Support", "photo", body)
            self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "validation_error"), body)
        self.unit.refresh_from_db()
        self.assertEqual(self.unit.photo_key, "")

    def upload(self, kind):
        from apps.core import storage

        self.unit.refresh_from_db()
        storage.put_bytes(getattr(self.unit, f"{kind}_key"), b"IMG", "image/jpeg")

    def test_order_of_steps(self):
        res = self.post("Owner", "approve")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "wrong_status"))
        res = self.post("Owner", "preview", {"content_type": "image/png"})
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "photo_missing"))
        self.photo()
        res = self.post("Owner", "preview", {"content_type": "image/png"})  # link issued, nothing uploaded
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "photo_missing"))
        self.upload("photo")
        self.post("Owner", "preview", {"content_type": "image/png"})
        res = self.post("Owner", "approve")  # preview link issued, nothing uploaded
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "preview_missing"))
        res = self.photo()  # a new photo throws the preview away
        self.assertEqual((res.data["status"], res.data["has_preview"]), ("awaiting_photo", False))
        self.upload("photo")
        self.post("Owner", "preview", {"content_type": "image/png"})
        self.upload("preview")
        self.assertEqual(self.post("Owner", "approve").status_code, 200)
        res = self.photo()
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "wrong_status"))

    def test_replaced_images_are_deleted(self):
        from apps.core import storage

        self.photo()  # photo.jpg
        self.upload("photo")
        old_photo = self.unit.photo_key
        self.post("Owner", "preview", {"content_type": "image/png"})
        self.upload("preview")
        old_preview = self.unit.preview_key
        with self.captureOnCommitCallbacks(execute=True):
            self.photo(content_type="image/png")  # photo.png replaces photo.jpg and drops the preview
        self.assertFalse(storage.exists(old_photo))
        self.assertFalse(storage.exists(old_preview))

    def test_photo_audit_keeps_old_consent_and_preview(self):
        from apps.core.models import AuditLog

        self.photo()
        self.upload("photo")
        self.post("Owner", "preview", {"content_type": "image/png"})
        self.photo(consent_at="2026-11-19T08:00:00Z")
        row = AuditLog.objects.filter(table_name="fulfilment_lithophaneunit", action="update").order_by("-id")[0]
        self.assertEqual(row.before_json["consent_at"], "2026-11-18T10:00:00+00:00")
        self.assertTrue(row.before_json["preview_key"])
        self.assertEqual((row.after_json["consent_at"], row.after_json["preview_key"]), ("2026-11-19T08:00:00+00:00", ""))

    def test_cancelled_order_refused_on_every_action(self):
        self.photo()
        self.upload("photo")
        self.post("Owner", "preview", {"content_type": "image/png"})
        sales.cancel_order(actor=self.users["Owner"], order_id=self.order.pk)
        for action, body in (("photo", {"consent_at": self.consent, "content_type": "image/jpeg"}),
                             ("preview", {"content_type": "image/png"}), ("approve", {})):
            res = self.post("Support", action, body)
            self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "order_not_active"), action)

    def test_roles(self):
        self.as_("Packing")
        self.assertEqual(self.client.get("/api/v1/lithophane/").status_code, 403)
        self.assertEqual(self.photo("Packing").status_code, 403)
        self.as_("Production")
        self.assertEqual(self.client.get("/api/v1/lithophane/").status_code, 200)
        for action, body in (("photo", {"consent_at": self.consent, "content_type": "image/jpeg"}),
                             ("preview", {"content_type": "image/png"}), ("approve", {})):
            self.assertEqual(self.post("Production", action, body).status_code, 403, action)

    def test_filters(self):
        self.as_("Support")
        self.assertEqual(self.client.get("/api/v1/lithophane/", {"status": "awaiting_photo"}).data["count"], 1)
        self.assertEqual(self.client.get("/api/v1/lithophane/", {"status": "approved"}).data["count"], 0)
        self.assertEqual(self.client.get("/api/v1/lithophane/", {"order": self.order.pk}).data["count"], 1)
        self.assertEqual(self.client.get("/api/v1/lithophane/", {"search": "LP-0001"}).data["count"], 1)
