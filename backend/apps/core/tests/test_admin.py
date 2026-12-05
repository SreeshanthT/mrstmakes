from decimal import Decimal

from django.apps import apps
from django.contrib import admin
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from apps.core.admin_base import AuditedAdmin, ReadOnlyAdmin
from apps.core.models import AuditLog
from apps.core.tests.factories import finished_batch_lot, make_printer, make_product, make_spool, make_user
from apps.inventory.models import StockLot
from apps.sales import services as sales
from apps.sales.models import Channel, Customer

OUR_APPS = ("core", "catalog", "production", "inventory", "sales", "fulfilment", "store", "honeycomb")
EDITABLE = {"catalog.product", "catalog.printer", "catalog.filamentspool", "catalog.lithophanesize", "catalog.component", "sales.channel",
            "sales.customer"}


class AdminTests(TestCase):
    def setUp(self):
        self.root = User.objects.create_superuser("root", "root@example.com", "pw12345")
        self.client.force_login(self.root)
        owner = make_user()
        self.product = make_product()
        _, self.lot = finished_batch_lot(owner, self.product, make_printer(), make_spool())
        order = sales.create_order(actor=owner, channel=Channel.objects.get(code="amazon"),
                                   customer=Customer.objects.create(name="Anu"), channel_order_ref="402-1",
                                   items=[{"product": self.product, "qty": 1}])
        sales.confirm_order(actor=owner, order_id=order.pk)

    def test_quote_change_page_never_shows_storage_keys(self):
        import datetime
        from decimal import Decimal

        from django.utils import timezone

        from apps.catalog import services as catalog
        from apps.catalog.models import Product
        from apps.store.models import LithophaneQuote

        litho = Product.objects.create(sku="LITHO-ADM", name="Lithophane", category="lithophane",
                                       tracking_level="unit")
        size = catalog.create_size(actor=None, name="Admin size", width_mm=Decimal("100"), height_mm=Decimal("100"),
                                   product=litho)
        keys = {"photo_key": "store/q/photo-secret.jpg", "preview_key": "store/q/preview-secret.png",
                "stl_key": "store/q/model-secret.stl", "sliced_3mf_key": "store/q/sliced-secret.3mf"}
        quote = LithophaneQuote.objects.create(size=size, expires_at=timezone.now() + datetime.timedelta(days=7),
                                               **keys)
        page = self.client.get(reverse("admin:store_lithophanequote_change", args=[quote.pk]))
        self.assertEqual(page.status_code, 200)
        for value in keys.values():
            self.assertNotContains(page, value)
        self.assertContains(page, str(quote.token))

    def models(self):
        return [m for name in OUR_APPS for m in apps.get_app_config(name).get_models()]

    def label(self, model):
        return f"{model._meta.app_label}.{model._meta.model_name}"

    def test_every_model_is_registered_with_the_right_base(self):
        for model in self.models():
            self.assertIn(model, admin.site._registry, self.label(model))
            model_admin = admin.site._registry[model]
            expected = AuditedAdmin if self.label(model) in EDITABLE else ReadOnlyAdmin
            self.assertIsInstance(model_admin, expected, self.label(model))

    def test_pages_load_for_every_model(self):
        for model in self.models():
            meta = model._meta
            url = reverse(f"admin:{meta.app_label}_{meta.model_name}_changelist")
            self.assertEqual(self.client.get(url).status_code, 200, url)
            obj = model.objects.first()
            if obj is not None:
                url = reverse(f"admin:{meta.app_label}_{meta.model_name}_change", args=[obj.pk])
                self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_read_only_models_refuse_add_change_delete(self):
        request = self.client.get("/admin/").wsgi_request
        for model in self.models():
            if self.label(model) in EDITABLE:
                continue
            model_admin = admin.site._registry[model]
            perms = (model_admin.has_add_permission(request), model_admin.has_change_permission(request),
                     model_admin.has_delete_permission(request))
            self.assertEqual(perms, (False, False, False), self.label(model))

    def test_stock_cannot_be_changed_in_admin(self):
        url = reverse("admin:inventory_stocklot_change", args=[self.lot.pk])
        self.client.post(url, {"on_hand": 999, "reserved": 0, "location": "X", "unit_cost": "0"})
        self.lot.refresh_from_db()
        self.assertEqual(self.lot.on_hand, 9)
        self.assertEqual(self.client.post(reverse("admin:inventory_stocklot_add"), {}).status_code, 403)
        self.assertEqual(
            self.client.post(reverse("admin:inventory_stocklot_delete", args=[self.lot.pk]), {"post": "yes"}).status_code,
            403,
        )
        self.assertTrue(StockLot.objects.filter(pk=self.lot.pk).exists())

    def test_editable_models_are_audited_and_never_deleted(self):
        request = self.client.get("/admin/").wsgi_request
        for label in EDITABLE:
            model_admin = admin.site._registry[apps.get_model(label)]
            self.assertTrue(model_admin.has_change_permission(request), label)
            self.assertFalse(model_admin.has_delete_permission(request), label)
        url = reverse("admin:sales_customer_add")
        res = self.client.post(url, {"name": "Biju", "phone": "", "email": "", "address_json": "{}", "active": "on"})
        self.assertEqual(res.status_code, 302, res.content[:500])
        row = AuditLog.objects.get(table_name="sales_customer", action="create")
        self.assertEqual((row.actor, row.after_json["name"], row.after_json["via"]), (self.root, "Biju", "admin"))

    def test_service_only_fields_are_read_only(self):
        printer = make_printer("A1-09")
        request = self.client.get("/admin/").wsgi_request
        self.assertIn("status", admin.site._registry[type(printer)].get_readonly_fields(request, printer))
        spool = make_spool()
        self.assertIn("grams_left", admin.site._registry[type(spool)].get_readonly_fields(request, spool))
        amazon = Channel.objects.get(code="amazon")
        self.assertEqual(set(admin.site._registry[Channel].get_readonly_fields(request, amazon)), {"code", "kind"})

    def test_new_spool_starts_full(self):
        url = reverse("admin:catalog_filamentspool_add")
        res = self.client.post(url, {"material": "PETG", "colour": "black", "brand": "", "grams_initial": "1000",
                                     "cost_per_kg": "950"})  # no grams_left on the add form
        self.assertEqual(res.status_code, 302, res.content[:500])
        from apps.catalog.models import FilamentSpool

        self.assertEqual(FilamentSpool.objects.get(material="PETG").grams_left, Decimal("1000"))


    def customer_form(self, **changes):
        data = {"name": "Anu", "phone": "", "email": "", "address_json": "{}", "active": "on"}
        data.update(changes)
        return data

    def test_update_is_audited_with_json_values_and_no_row_without_changes(self):
        customer = Customer.objects.get(name="Anu")
        url = reverse("admin:sales_customer_change", args=[customer.pk])
        res = self.client.post(url, self.customer_form(address_json='{"city": "Kochi"}', phone="+919446000111"))
        self.assertEqual(res.status_code, 302, res.content[:500])
        row = AuditLog.objects.get(table_name="sales_customer", action="update")
        self.assertEqual(row.before_json, {"address_json": {}, "phone": ""})
        self.assertEqual(row.after_json, {"address_json": {"city": "Kochi"}, "phone": "+919446000111", "via": "admin"})
        self.client.post(url, self.customer_form(address_json='{"city": "Kochi"}', phone="+919446000111"))
        self.assertEqual(AuditLog.objects.filter(table_name="sales_customer", action="update").count(), 1)

    def test_commission_bounds_hold_in_admin(self):
        amazon = Channel.objects.get(code="amazon")
        url = reverse("admin:sales_channel_change", args=[amazon.pk])
        for bad in ("150", "-5"):
            res = self.client.post(url, {"commission_pct": bad, "active": "on"})
            self.assertEqual(res.status_code, 200, bad)  # form shown again with the error
            self.assertTrue(res.context["adminform"].form.errors, bad)
        amazon.refresh_from_db()
        self.assertEqual(amazon.commission_pct, Decimal("0"))

    def test_printer_costs_are_edited_and_audited(self):
        printer = make_printer("A1-07")
        url = reverse("admin:catalog_printer_change", args=[printer.pk])
        form = {"code": "A1-07", "name": "Bambu A1", "model": "", "serial_no": "", "avg_watts": "100",
                "purchase_cost": "30000", "resale_value": "6000", "parts_budget": "6000", "life_hours": "5000",
                "active": "on"}
        res = self.client.post(url, form)
        self.assertEqual(res.status_code, 302, res.content[:500])
        printer.refresh_from_db()
        self.assertEqual(printer.wear_rate_per_hour(), Decimal("6.0000"))
        row = AuditLog.objects.get(table_name="catalog_printer", action="update")
        self.assertEqual(Decimal(row.after_json["purchase_cost"]), Decimal("30000"))
        res = self.client.post(url, {**form, "resale_value": "40000"})
        self.assertEqual(res.status_code, 200)  # shown again with the error
        self.assertIn("resale_value", res.context["adminform"].form.errors)

    def test_keys_and_raw_payloads_are_hidden(self):
        from apps.core.models import SyncEvent

        SyncEvent.objects.create(source="fake", external_id="e1", payload_json={"name": "Anu", "phone": "9446"})
        page = self.client.get(reverse("admin:core_syncevent_change", args=[SyncEvent.objects.get().pk]))
        self.assertNotContains(page, "9446")
        page = self.client.get(reverse("admin:catalog_product_change", args=[self.product.pk]))
        self.assertNotContains(page, 'name="stl_key"')
