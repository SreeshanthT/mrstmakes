"""Parts stock: lots of good leftover parts, with their own ledger (docs/05 part_stock_lot, #109)."""
from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APITestCase

from apps.catalog import services as catalog
from apps.core.exceptions import DomainError
from apps.core.tests.factories import make_product, make_user
from apps.inventory import services
from apps.inventory.models import PartStockLot, PartStockMovement


class PartStockTests(TestCase):
    def setUp(self):
        self.owner = make_user("owner")
        self.dino = make_product("DINO-01", name="Dino")
        self.leg = catalog.create_part(actor=self.owner, product_id=self.dino.pk, name="Leg", qty_per_product=4)

    def test_receive_and_use_oldest_first(self):
        first = services.receive_parts(actor=self.owner, part=self.leg, batch=None, qty=3, unit_cost=Decimal("2.50"))
        second = services.receive_parts(actor=self.owner, part=self.leg, batch=None, qty=5, unit_cost=Decimal("3.10"))
        self.assertEqual(services.parts_available(self.leg), 8)
        taken = services.use_parts(actor=self.owner, part=self.leg, qty=4, batch=None)
        self.assertEqual([(lot.pk, n, cost) for lot, n, cost in taken],
                         [(first.pk, 3, Decimal("2.50")), (second.pk, 1, Decimal("3.10"))])
        self.assertEqual([lot.on_hand for lot in PartStockLot.objects.order_by("id")], [0, 4])

    def test_bad_quantities_and_costs_are_refused(self):
        services.receive_parts(actor=self.owner, part=self.leg, batch=None, qty=3, unit_cost=1)
        self.assertEqual(services.use_parts(actor=self.owner, part=self.leg, qty=0, batch=None), [])
        for call, code in ((lambda: services.use_parts(actor=self.owner, part=self.leg, qty=-2, batch=None), "qty_required"),
                           (lambda: services.receive_parts(actor=self.owner, part=self.leg, batch=None, qty=1,
                                                           unit_cost=Decimal("-1")), "bad_cost")):
            with self.subTest(code), self.assertRaises(DomainError) as err:
                call()
            self.assertEqual(err.exception.code, code)
        self.assertEqual(services.parts_available(self.leg), 3)

    def test_each_lot_used_is_audited(self):
        from apps.core.models import AuditLog

        a = services.receive_parts(actor=self.owner, part=self.leg, batch=None, qty=3, unit_cost=1)
        b = services.receive_parts(actor=self.owner, part=self.leg, batch=None, qty=3, unit_cost=1)
        services.use_parts(actor=self.owner, part=self.leg, qty=4, batch=None)
        rows = AuditLog.objects.filter(table_name="inventory_partstocklot", action="adjust_stock")
        self.assertEqual(sorted((r.row_id, r.after_json["used"]) for r in rows), [(str(a.pk), 3), (str(b.pk), 1)])

    def test_use_is_all_or_nothing(self):
        services.receive_parts(actor=self.owner, part=self.leg, batch=None, qty=3, unit_cost=1)
        with self.assertRaises(DomainError) as err:
            services.use_parts(actor=self.owner, part=self.leg, qty=4, batch=None)
        self.assertEqual(err.exception.code, "not_enough_parts")
        self.assertEqual(services.parts_available(self.leg), 3)
        self.assertEqual(PartStockMovement.objects.filter(movement_type="parts_used").count(), 0)

    def test_scrap_and_adjust_need_a_reason_and_stay_above_zero(self):
        lot = services.receive_parts(actor=self.owner, part=self.leg, batch=None, qty=5, unit_cost=1)
        for call, code in ((lambda: services.scrap_parts(actor=self.owner, lot=lot, qty=1, reason=" "), "reason_required"),
                           (lambda: services.scrap_parts(actor=self.owner, lot=lot, qty=6, reason="cracked"),
                            "not_enough_parts"),
                           (lambda: services.adjust_parts(actor=self.owner, lot=lot, qty=-6, reason="count"),
                            "not_enough_parts"),
                           (lambda: services.adjust_parts(actor=self.owner, lot=lot, qty=0, reason="count"),
                            "zero_adjustment")):
            with self.subTest(code), self.assertRaises(DomainError) as err:
                call()
            self.assertEqual(err.exception.code, code)
        services.scrap_parts(actor=self.owner, lot=lot, qty=2, reason="cracked")
        lot = services.adjust_parts(actor=self.owner, lot=lot, qty=1, reason="found one")
        self.assertEqual(lot.on_hand, 4)
        self.assertEqual(list(lot.movements.order_by("id").values_list("movement_type", "qty")),
                         [("parts_in", 5), ("scrap", 2), ("adjust", 1)])

    def test_the_ledger_check_catches_a_tampered_part_lot(self):
        lot = services.receive_parts(actor=self.owner, part=self.leg, batch=None, qty=5, unit_cost=1)
        self.assertEqual(services.find_mismatches(), [])
        PartStockLot.objects.filter(pk=lot.pk).update(on_hand=9)
        self.assertEqual(services.find_mismatches(), [{"part_lot_id": lot.pk, "cached": {"on_hand": 9},
                                                       "ledger": {"on_hand": 5}}])
        result = services.run_ledger_check()
        self.assertEqual(len(result), 1)

    def test_parts_are_never_sellable_stock(self):
        services.receive_parts(actor=self.owner, part=self.leg, batch=None, qty=5, unit_cost=1)
        self.assertEqual(services.available_for(self.dino), 0)


class PartStockApiTests(APITestCase):
    def setUp(self):
        self.owner = make_user("owner")
        self.dino = make_product("DINO-01", name="Dino")
        self.leg = catalog.create_part(actor=self.owner, product_id=self.dino.pk, name="Leg", qty_per_product=4)
        self.lot = services.receive_parts(actor=self.owner, part=self.leg, batch=None, qty=5, unit_cost=Decimal("2.5"))

    def test_production_manager_reads_without_costs_and_may_not_scrap(self):
        self.client.force_authenticate(make_user("maker", "Production"))
        rows = self.client.get(f"/api/v1/part-stock/?product={self.dino.pk}").data["results"]
        self.assertEqual([(r["part_name"], r["on_hand"]) for r in rows], [("Leg", 5)])
        self.assertNotIn("unit_cost", rows[0])
        self.assertEqual(self.client.get("/api/v1/part-stock/?product=x").data["results"], [])
        res = self.client.post(f"/api/v1/part-stock/{self.lot.pk}/scrap/", {"qty": 1, "reason": "x"}, format="json")
        self.assertEqual(res.status_code, 403)

    def test_owner_scraps_with_a_reason(self):
        self.client.force_authenticate(self.owner)
        res = self.client.post(f"/api/v1/part-stock/{self.lot.pk}/scrap/", {"qty": 2, "reason": "cracked"}, format="json")
        self.assertEqual((res.status_code, res.data["on_hand"], res.data["unit_cost"]), (200, 3, "2.50"))
        res = self.client.post(f"/api/v1/part-stock/{self.lot.pk}/adjust/", {"qty": 1, "reason": ""}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_packing_sees_no_parts_stock(self):
        self.client.force_authenticate(make_user("packer", "Packing"))
        self.assertEqual(self.client.get("/api/v1/part-stock/").status_code, 403)



class PartStockRoleMigrationTests(TestCase):
    def test_migration_adds_the_view_and_keeps_the_owners_edits(self):
        import importlib

        from django.apps import apps as django_apps
        from django.contrib.auth.models import Group, Permission

        from apps.core.models import AuditLog

        migration = importlib.import_module("apps.inventory.migrations.0004_production_manager_part_stock")
        group = Group.objects.get(name="Production Manager")
        view = Permission.objects.get(content_type__app_label="inventory", codename="view_partstocklot")
        extra = Permission.objects.get(codename="view_salesorder")
        group.permissions.remove(view)
        group.permissions.add(extra)
        AuditLog.objects.all().delete()
        migration.forwards(django_apps, None)
        self.assertTrue({view, extra} <= set(group.permissions.all()))
        self.assertEqual(AuditLog.objects.filter(table_name="auth_group", row_id=str(group.pk)).count(), 1)
        migration.backwards(django_apps, None)
        self.assertNotIn(view, set(group.permissions.all()))
        self.assertIn(extra, set(group.permissions.all()))
