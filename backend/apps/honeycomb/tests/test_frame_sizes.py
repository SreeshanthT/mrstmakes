"""Honeycomb frame sizes: model rules, seeding and the staff API (docs/06 "/honeycomb/frame-sizes/"; #244)."""
from rest_framework.test import APITestCase

from apps.catalog.models import Product
from apps.core.models import AuditLog
from apps.core.tests.factories import make_user
from apps.honeycomb.models import FrameSize
from apps.production.models import SlicerProfile

URL = "/api/v1/honeycomb/frame-sizes/"


class FrameSizeFixture(APITestCase):
    def setUp(self):
        self.owner = make_user("owner", "Owner")
        self.client.force_authenticate(self.owner)
        self.product = Product.objects.get(sku="HONEYCOMB")

    def body(self, **over):
        return {"name": "Tall", "shape": "rect", "art_width_mm": "150", "art_height_mm": "200",
                "frame_width_mm": "12", "product": self.product.pk, **over}

    def create(self, **over):
        return self.client.post(URL, self.body(**over), format="json")

    def fields(self, res):
        return set(res.data["error"]["fields"])


class SeedTests(FrameSizeFixture):
    def test_the_old_apps_six_sizes_are_seeded_on_a_honeycomb_product(self):
        self.assertEqual((self.product.category, self.product.tracking_level), ("honeycomb", "unit"))
        sizes = {(s.name, s.shape): s for s in FrameSize.objects.filter(style="honeycomb")}
        self.assertEqual(set(sizes), {("Small", "rect"), ("Medium", "rect"), ("Large", "rect"),
                                      ("Medium", "hexagon"), ("Medium", "circle"), ("Medium oval", "circle")})
        large = self.client.get(f"{URL}{sizes['Large', 'rect'].pk}/").data
        self.assertEqual(large["problem"], None)
        self.assertEqual([(o["orient"], o["outer_mm"], o["panels"]) for o in large["orientations"]],
                         [("portrait", [252.0, 309.0], 2), ("landscape", [309.0, 252.0], 2)])
        circle = self.client.get(f"{URL}{sizes['Medium', 'circle'].pk}/").data
        self.assertEqual([o["orient"] for o in circle["orientations"]], ["portrait"])  # equal sides: one piece
        self.assertEqual(len(circle["orientations"][0]["outer_poly"]), 144)

    def test_listed_in_store_order(self):
        names = [(s["name"], s["shape"]) for s in self.client.get(f"{URL}?style=honeycomb").data["results"]]
        self.assertEqual(names[:3], [("Small", "rect"), ("Medium", "rect"), ("Large", "rect")])


class RuleTests(FrameSizeFixture):
    def test_create_audits_and_answers_with_drawings(self):
        res = self.create()
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual([o["orient"] for o in res.data["orientations"]], ["portrait", "landscape"])
        self.assertTrue(AuditLog.objects.filter(table_name="honeycomb_framesize", action="create").exists())

    def test_too_big_for_the_printer_is_refused_with_the_engines_reason(self):
        res = self.create(art_width_mm="260", art_height_mm="300")  # 284 mm short side
        self.assertEqual(res.status_code, 400)
        self.assertIn("254 mm", res.data["error"]["fields"]["art_width_mm"][0])

    def test_ranges_orientation_and_product(self):
        self.assertEqual(self.fields(self.create(art_width_mm="40")), {"art_width_mm"})
        self.assertEqual(self.fields(self.create(frame_width_mm="5")), {"frame_width_mm"})
        self.assertEqual(self.fields(self.create(allow_portrait=False, allow_landscape=False)), {"allow_portrait"})
        self.assertEqual(self.fields(self.create(art_width_mm="40", allow_portrait=False, allow_landscape=False)),
                         {"art_width_mm", "allow_portrait"})  # both at once
        lamp = Product.objects.create(sku="LAMP", name="Lamp", category="decor")
        self.assertEqual(self.fields(self.create(product=lamp.pk)), {"product"})
        # the add-on price is gone (#320): its cost is a bill-of-materials line; a value sent is ignored
        res = self.create(name="Tiny", addon_price="-1")
        self.assertEqual(res.status_code, 201)
        self.assertNotIn("addon_price", res.data)

    def test_a_round_size_needs_no_orientation_flag(self):
        res = self.create(name="Round", shape="circle", art_width_mm="200", art_height_mm="200",
                          allow_portrait=False, allow_landscape=False)
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual([o["orient"] for o in res.data["orientations"]], ["portrait"])

    def test_names_are_unique_per_shape_in_any_case(self):
        res = self.create(name="medium")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "duplicate_name"))
        self.assertEqual(self.create(name="medium", shape="hexagon", art_width_mm="160", art_height_mm="185")
                         .status_code, 400)  # Medium hexagon is seeded too
        self.assertEqual(self.create(name="Medium", shape="rect", art_width_mm="150").status_code, 400)

    def test_profiles_must_be_active_and_of_the_right_kind(self):
        process = SlicerProfile.objects.get(name="Honeycomb 0.20 mm")
        filament = SlicerProfile.objects.get(name="Matte black PLA")
        res = self.create(process_profile=filament.pk, filament_profile=process.pk)
        self.assertEqual(self.fields(res), {"process_profile", "filament_profile"})
        res = self.create(process_profile=process.pk, filament_profile=filament.pk)
        self.assertEqual((res.status_code, res.data["process_profile"]), (201, process.pk))

    def test_edit_audits_only_what_changed_and_there_is_no_delete(self):
        size = FrameSize.objects.get(name="Small", shape="rect", style="honeycomb")
        res = self.client.patch(f"{URL}{size.pk}/", {"active": False, "sort_order": 7}, format="json")
        self.assertEqual((res.status_code, res.data["active"]), (200, False))
        row = AuditLog.objects.filter(table_name="honeycomb_framesize", action="update").latest("pk")
        self.assertEqual(set(row.after_json), {"active", "sort_order"})
        self.assertEqual(self.client.delete(f"{URL}{size.pk}/").status_code, 405)
        self.assertTrue(FrameSize.objects.filter(pk=size.pk).exists())

    def test_a_size_whose_product_changed_can_still_be_made_inactive(self):
        size = FrameSize.objects.get(name="Small", shape="rect", style="honeycomb")
        Product.objects.filter(pk=self.product.pk).update(active=False)
        res = self.client.patch(f"{URL}{size.pk}/", {"active": False}, format="json")
        self.assertEqual(res.status_code, 200, res.data)


class ProfileInUseTests(FrameSizeFixture):
    def test_a_profile_a_frame_size_chose_cannot_be_made_inactive(self):
        from apps.production import profiles

        spare = profiles.create_profile(actor=None, name="Spare", kind="process",
                                        base_preset="process_standard_0.20.json", overrides={})
        size = FrameSize.objects.get(name="Large", shape="rect", style="honeycomb")
        res = self.client.patch(f"{URL}{size.pk}/", {"process_profile": spare.pk}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        res = self.client.patch(f"/api/v1/slicer-profiles/{spare.pk}/", {"active": False}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "profile_in_use"))

    def test_an_unchanged_profile_is_not_checked_again_on_edit(self):
        from apps.production import profiles

        old = profiles.create_profile(actor=None, name="Old", kind="process",
                                      base_preset="process_standard_0.20.json", overrides={})
        size = FrameSize.objects.get(name="Small", shape="rect", style="honeycomb")
        FrameSize.objects.filter(pk=size.pk).update(process_profile=old)
        SlicerProfile.objects.filter(pk=old.pk).update(active=False)  # made inactive some other way
        res = self.client.patch(f"{URL}{size.pk}/", {"active": False}, format="json")
        self.assertEqual(res.status_code, 200, res.data)

    def test_numbers_passed_in_another_form_are_no_change(self):
        from decimal import Decimal

        from apps.honeycomb import services

        size = FrameSize.objects.get(name="Small", shape="rect", style="honeycomb")
        before = AuditLog.objects.count()
        services.update_size(actor=self.owner, size_id=size.pk, frame_width_mm=Decimal("12"), sort_order=size.sort_order)
        self.assertEqual(AuditLog.objects.count(), before)


class PermissionTests(FrameSizeFixture):
    def test_production_manager_manages_and_packing_reads(self):
        self.client.force_authenticate(make_user("pm", "Production Manager"))
        self.assertEqual(self.create().status_code, 201)
        self.client.force_authenticate(make_user("packer", "Packing"))
        self.assertEqual(self.client.get(URL).status_code, 200)
        self.assertEqual(self.create(name="Other").status_code, 403)

    def test_support_and_anonymous_are_refused(self):
        self.client.force_authenticate(make_user("support", "Support"))
        self.assertEqual(self.client.get(URL).status_code, 403)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(URL).status_code, 401)
