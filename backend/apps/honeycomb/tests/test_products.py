"""Three honeycomb products (#327): each style has its own frames; black & white's AMS allowance is in its
prices (the desk stand is a product of its own, #336). The engine builds for real; the slicer is mocked."""
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from apps.catalog import bom
from apps.catalog import services as catalog
from apps.core.tests.factories import make_user
from apps.honeycomb import engine, services
from apps.honeycomb.models import FrameSize
from apps.honeycomb.tests.test_exact_price import SLICER, PriceFixture, answer
from apps.honeycomb.tests.test_quotes import BASE
from apps.sales.services import quote_price

URL = "/api/v1/honeycomb/frame-sizes/"


class ProductFixture(PriceFixture):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.client.force_authenticate(make_user())
        FrameSize.objects.filter(style="duo").delete()  # these tests make black & white frames by copying

    def copy(self, frame, style, **extra):
        res = self.client.post(f"{URL}{frame.pk}/copy/", {"style": style, **extra}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        return FrameSize.objects.get(pk=res.data["id"])

    def estimate(self, frame, orient="portrait", **body):
        return self.client.post(f"{BASE}estimate/", {"frame": frame.pk, "orient": orient, **body}, format="json")


class FrameRuleTests(ProductFixture):
    def test_make_stands_links_a_stand_product_per_orientation_and_builds_its_stl(self):
        from apps.catalog.models import Product

        with self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(f"{URL}{self.small.pk}/make-stands/")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["made"], [f"STAND-{self.small.pk}-P", f"STAND-{self.small.pk}-L"])
        self.assertEqual([s["orient"] for s in res.data["stands"]], ["portrait", "landscape"])
        stand = Product.objects.get(sku=f"STAND-{self.small.pk}-P")
        self.assertEqual((stand.category, stand.tracking_level, stand.units_per_plate), ("accessory", "batch", 1))
        self.assertTrue(stand.name.startswith("Desk stand – Small"))
        self.assertEqual(stand.specs[1]["label"], "Size")
        self.assertTrue(stand.stl_key)  # made from the frame on the honeycomb worker
        self.assertTrue(self.client.get(f"{URL}{self.small.pk}/").data["stands"][0]["has_stl"])
        # both made: asked again, nothing new
        res = self.client.post(f"{URL}{self.small.pk}/make-stands/")
        self.assertEqual((res.status_code, res.data["made"]), (200, []))

    def test_a_stand_is_unlinked_when_it_no_longer_fits_and_a_failed_stl_is_built_again(self):
        from apps.catalog.models import Product
        from apps.core.models import AuditLog

        # the first build fails: the stand is linked without an STL, and the button builds it again
        with mock.patch.object(engine, "make_stand", side_effect=RuntimeError("boom")),                 self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(f"{URL}{self.small.pk}/make-stands/")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertFalse(any(s["has_stl"] for s in self.client.get(f"{URL}{self.small.pk}/").data["stands"]))
        self.assertTrue(AuditLog.objects.filter(table_name="catalog_product", after_json__stl_build="failed")
                        .exists())
        with self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(f"{URL}{self.small.pk}/make-stands/")
        self.assertEqual((res.status_code, res.data["made"]), (200, []))
        self.assertTrue(all(s["has_stl"] for s in self.client.get(f"{URL}{self.small.pk}/").data["stands"]))
        # no longer offered in landscape: its stand is unlinked
        res = self.client.patch(f"{URL}{self.small.pk}/", {"allow_landscape": False}, format="json")
        self.assertEqual((res.data["stand_portrait"] is not None, res.data["stand_landscape"]), (True, None))
        # a new size fits neither stand: both are unlinked, the products stay
        res = self.client.patch(f"{URL}{self.small.pk}/", {"frame_width_mm": "14"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual((res.data["stand_portrait"], res.data["stands"]), (None, []))
        self.assertTrue(Product.objects.filter(sku=f"STAND-{self.small.pk}-P").exists())
        # made again: a free SKU, whatever gaps the earlier ones left
        Product.objects.create(sku=f"STAND-{self.small.pk}-P-3", name="Renamed", category="accessory")
        Product.objects.filter(sku=f"STAND-{self.small.pk}-P").update(sku=f"STAND-{self.small.pk}-P-2")
        Product.objects.create(sku=f"STAND-{self.small.pk}-P", name="Taken", category="accessory")
        with mock.patch("apps.honeycomb.tasks.build_stand.delay"):
            res = self.client.post(f"{URL}{self.small.pk}/make-stands/")
        self.assertEqual(res.data["made"], [f"STAND-{self.small.pk}-P-4"])
        # Support may not make stands; an inactive or unit-tracked product is no stand
        stand = Product.objects.get(sku=f"STAND-{self.small.pk}-P-4")
        for change in ({"active": False}, {"tracking_level": "unit"}):
            with self.subTest(change):
                Product.objects.filter(pk=stand.pk).update(**{"active": True, "tracking_level": "batch", **change})
                res = self.client.patch(f"{URL}{self.small.pk}/", {"stand_portrait": None}, format="json")
                res = self.client.patch(f"{URL}{self.small.pk}/", {"stand_portrait": stand.pk}, format="json")
                self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["stand_portrait"]))
        self.client.force_authenticate(make_user("support", role="Support"))
        self.assertEqual(self.client.post(f"{URL}{self.small.pk}/make-stands/").status_code, 403)

    def test_build_stand_skips_what_is_gone(self):
        self.assertEqual(services.run_build_stand(self.small.pk, "portrait", 999999), "skipped")
        self.assertEqual(services.run_build_stand(999999, "portrait", self.small.product_id), "skipped")

    def test_stand_and_style_rules(self):
        duo = self.copy(self.small, "duo")
        # a stand is a batch-tracked accessory: the frame's own honeycomb product is not one
        for frame, body, field in ((duo, {"stand_portrait": self.small.product_id}, "stand_portrait"),
                                   (self.small, {"style": "neon"}, "style")):
            with self.subTest(body):
                res = self.client.patch(f"{URL}{frame.pk}/", body, format="json")
                self.assertEqual(res.status_code, 400, res.data)
                self.assertIn(field, res.data["error"]["fields"])
        # the same name and shape may exist once per product
        res = self.client.post(f"{URL}{self.small.pk}/copy/", {"style": "duo"}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "duplicate_name"))

    def test_copy_keeps_the_values_and_the_bill_of_materials(self):
        hook = catalog.create_component(actor=None, name="Wall hook", unit_cost=Decimal("20"))
        bom.add_line(actor=None, owner=self.small, component_id=hook.pk, qty=2)
        bom.add_printed(actor=None, owner=self.small, name="Back", source="typed", grams=Decimal("5"), minutes=9)
        duo = self.copy(self.small, "duo", name="Small B&W")
        self.assertEqual((duo.name, duo.style, duo.product_id, duo.art_width_mm, duo.stand_portrait_id),
                         ("Small B&W", "duo", self.small.product_id, self.small.art_width_mm,
                          self.small.stand_portrait_id))
        self.assertEqual([(l.kind, l.component_id, l.name) for l in bom.lines(duo)],
                         [("component", hook.pk, ""), ("printed", None, "Back")])
        self.assertEqual(self.client.get(f"{URL}?style=duo").data["results"][0]["id"], duo.pk)
        res = self.client.post(f"{URL}{self.small.pk}/copy/", {"style": "line", "name": "x" * 61}, format="json")
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["name"]))
        self.client.force_authenticate(make_user("pm", role="Support"))
        self.assertEqual(self.client.post(f"{URL}{self.small.pk}/copy/", {"style": "line"}, format="json")
                         .status_code, 403)


    def test_lines_a_copy_leaves_out_are_named(self):
        hook = catalog.create_component(actor=None, name="Wall hook", unit_cost=Decimal("20"))
        bom.add_line(actor=None, owner=self.small, component_id=hook.pk, qty=1)
        bom.add_printed(actor=None, owner=self.small, name="Cap", source="file")
        catalog.update_component(actor=None, component_id=hook.pk, active=False)
        res = self.client.post(f"{URL}{self.small.pk}/copy/", {"style": "duo"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["skipped_bom_lines"], ["Wall hook (inactive component)",
                                                         "Cap (waiting for its sliced file)"])

    def test_a_style_change_prices_the_designs_at_the_frame_again(self):
        from apps.honeycomb.models import HoneycombDesign, HoneycombDesignPrice

        ready = HoneycombDesign.objects.create(name="Lotus", status="ready")
        draft = HoneycombDesign.objects.create(name="Rose")
        for design in (ready, draft):
            HoneycombDesignPrice.objects.create(design=design, frame=self.small)
        with mock.patch.object(services, "reprice_design") as reprice:
            self.client.patch(f"{URL}{self.small.pk}/", {"sort_order": 7}, format="json")
            reprice.assert_not_called()  # nothing the price depends on
            res = self.client.patch(f"{URL}{self.small.pk}/", {"style": "duo"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        reprice.assert_called_once_with(actor=mock.ANY, design_id=ready.pk)


class PriceTests(ProductFixture):
    def test_options_are_per_product(self):
        duo = self.copy(self.small, "duo")
        for style, frame in (("honeycomb", self.small), ("duo", duo)):
            with self.subTest(style):
                data = self.client.get(f"{BASE}options/?style={style}").data
                self.assertEqual(data["style"], style)
                self.assertEqual({f["style"] for f in data["frames"]}, {style})
                self.assertIn(frame.pk, [f["id"] for f in data["frames"]])
        engine_numbers = data["engine"]
        self.assertEqual((engine_numbers["duo_ink"], engine_numbers["stand_h"]), (engine.DUO_INK, engine.STAND_H))
        self.assertEqual(self.client.get(f"{BASE}options/?style=neon").status_code, 400)

    def test_black_and_white_estimate_has_the_ams_allowance(self):
        duo = self.copy(self.small, "duo")
        stats = services._reference_stats(duo, "portrait")
        lattice, wall = Decimal(str(stats["lattice_mm2"])), Decimal(str(stats["wall_mm"]))
        got = services.checked_estimate(duo, "portrait", lattice_mm2=lattice, wall_mm=wall)
        spec = duo.spec("portrait")
        frame_mm2 = Decimal(str(engine._area(spec["outer_poly"]) - engine._area(spec["art_poly"])))
        grams, minutes = services.grams_minutes(lattice_mm2=lattice, frame_mm2=frame_mm2, wall_mm=wall)
        least = services.floor(duo, "portrait", frame_mm2)
        purge, extra = services._ams(1)
        self.assertEqual((got["grams"], got["minutes"]),
                         (max(grams, least["grams"]) + purge, max(minutes, least["minutes"]) + extra))
        res = self.estimate(duo, lattice_mm2=str(lattice), wall_mm=str(wall))
        self.assertEqual((res.status_code, res.data["price"]), (200, str(got["price"])))
        # a duo frame prices only black & white
        res = self.estimate(duo, style="honeycomb", lattice_mm2=str(lattice), wall_mm=str(wall))
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["style"]))

    def test_a_black_and_white_piece_is_built_in_two_colours(self):
        duo = self.copy(self.small, "duo")
        quote = self.ready_quote()
        used = []

        def slice_part(stl, profiles):
            used.append(profiles["filament"].profile.name)
            return answer(minutes=100, grams=40.0)

        res, _ = self.price(quote, size=duo, slicer={"side_effect": slice_part}, style="duo")
        self.assertEqual(res.status_code, 202, res.data)
        quote.refresh_from_db()
        self.assertEqual(quote.status, "priced", quote.failure_reason)
        self.assertEqual(sorted(n.rsplit("_", 1)[-1] for n in quote.sliced_keys), ["black.stl", "white.stl"])
        self.assertEqual(sorted(used), ["Matte black PLA", "Matte white PLA"])
        self.assertEqual((quote.final_grams, quote.final_minutes), (Decimal("95.00"), 220))  # + 15 g, 20 min AMS


class ProductMigrationTests(TransactionTestCase):
    """honeycomb/0014: each frame gets a line-art copy, with its bill of materials, and line art moves to it."""

    # restore the seeded rows (roles, frames, settings) for the tests after this one; no available_apps, so no
    # post_migrate runs before they are restored (it would make the roles first)
    serialized_rollback = True
    BEFORE = [("honeycomb", "0013_frame_style")]
    AFTER = [("honeycomb", "0014_line_frames")]

    def tearDown(self):
        MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def test_line_frames_are_copied_and_line_art_moves(self):
        import datetime

        from django.utils import timezone

        executor = MigrationExecutor(connection)
        executor.migrate(self.BEFORE)
        apps = executor.loader.project_state(self.BEFORE).apps
        Frame = apps.get_model("honeycomb", "FrameSize")
        Quote = apps.get_model("honeycomb", "HoneycombQuote")
        Design = apps.get_model("honeycomb", "HoneycombDesign")
        Price = apps.get_model("honeycomb", "HoneycombDesignPrice")
        Component = apps.get_model("catalog", "Component")
        Line = apps.get_model("catalog", "BomLine")
        small = Frame.objects.get(name="Small", shape="rect")
        hook = Component.objects.create(name="Hook", unit="pc", unit_cost=Decimal("20"))
        Line.objects.create(frame_size=small, kind="component", component=hook, qty=1, sort_order=1)
        Line.objects.create(frame_size=small, kind="printed", name="Back", source="file", grams=Decimal("5"),
                            minutes=9, sliced_3mf_key="catalog/bom/1/x.3mf", qty=1, sort_order=2)
        Line.objects.create(frame_size=small, kind="printed", name="Cap", source="file", qty=1, sort_order=3)
        later = timezone.now() + datetime.timedelta(days=1)
        line_quote = Quote.objects.create(frame=small, settings={"style": "line"}, expires_at=later)
        black_quote = Quote.objects.create(frame=small, settings={"style": "honeycomb"}, expires_at=later)
        line_design = Design.objects.create(name="Lotus", settings={"style": "line"})
        black_design = Design.objects.create(name="Rose", settings={})
        line_price = Price.objects.create(design=line_design, frame=small)
        black_price = Price.objects.create(design=black_design, frame=small)
        count = Frame.objects.count()

        executor = MigrationExecutor(connection)
        executor.migrate(self.AFTER)
        apps = executor.loader.project_state(self.AFTER).apps
        Frame = apps.get_model("honeycomb", "FrameSize")
        Quote = apps.get_model("honeycomb", "HoneycombQuote")
        Price = apps.get_model("honeycomb", "HoneycombDesignPrice")
        Line = apps.get_model("catalog", "BomLine")
        self.assertEqual(Frame.objects.filter(style="line").count(), count)
        copy = Frame.objects.get(name="Small", shape="rect", style="line")
        self.assertEqual((copy.product_id, copy.art_width_mm, copy.active), (small.product_id, small.art_width_mm,
                                                                             small.active))
        self.assertEqual([(l.kind, l.name, l.source, l.sliced_3mf_key) for l in
                          Line.objects.filter(frame_size=copy).order_by("sort_order")],
                         [("component", "", "", ""), ("printed", "Back", "typed", "")])
        self.assertEqual((Quote.objects.get(pk=line_quote.pk).frame_id, Quote.objects.get(pk=black_quote.pk).frame_id),
                         (copy.pk, small.pk))
        self.assertEqual((Price.objects.get(pk=line_price.pk).frame_id, Price.objects.get(pk=black_price.pk).frame_id),
                         (copy.pk, small.pk))

        executor = MigrationExecutor(connection)
        executor.migrate(self.BEFORE)
        apps = executor.loader.project_state(self.BEFORE).apps
        self.assertEqual(apps.get_model("honeycomb", "FrameSize").objects.count(), count)
        self.assertEqual(apps.get_model("honeycomb", "HoneycombQuote").objects.get(pk=line_quote.pk).frame_id,
                         small.pk)


class DuoFramesMigrationTests(TransactionTestCase):
    """honeycomb/0020: black & white gets a copy of every all-black frame; a duo size already there is used."""

    serialized_rollback = True  # see ProductMigrationTests
    BEFORE = [("honeycomb", "0019_design_stock_product")]
    AFTER = [("honeycomb", "0020_duo_frames")]

    def tearDown(self):
        MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def test_duo_frames_are_copied_and_duo_art_moves(self):
        import datetime

        from django.utils import timezone

        executor = MigrationExecutor(connection)
        executor.migrate(self.BEFORE)
        apps = executor.loader.project_state(self.BEFORE).apps
        Frame = apps.get_model("honeycomb", "FrameSize")
        Quote = apps.get_model("honeycomb", "HoneycombQuote")
        Design = apps.get_model("honeycomb", "HoneycombDesign")
        Price = apps.get_model("honeycomb", "HoneycombDesignPrice")
        Component = apps.get_model("catalog", "Component")
        Line = apps.get_model("catalog", "BomLine")
        black = Frame.objects.filter(style="honeycomb")
        small = black.get(name="Small", shape="rect")
        medium = black.get(name="Medium", shape="rect")
        Frame.objects.filter(pk=small.pk).update(stand_portrait_id=small.product_id)
        hook = Component.objects.create(name="Hook", unit="pc", unit_cost=Decimal("20"))
        Line.objects.create(frame_size=small, kind="component", component=hook, qty=1, sort_order=1)
        Line.objects.create(frame_size=small, kind="printed", name="Back", source="file", grams=Decimal("5"),
                            minutes=9, sliced_3mf_key="catalog/bom/1/x.3mf", qty=1, sort_order=2)
        own = Frame.objects.create(style="duo", name="medium", shape="rect", art_width_mm=Decimal("170"),
                                   art_height_mm=Decimal("200"), product_id=medium.product_id)
        later = timezone.now() + datetime.timedelta(days=1)
        duo_quote = Quote.objects.create(frame=small, settings={"style": "duo"}, expires_at=later)
        black_quote = Quote.objects.create(frame=small, settings={"style": "honeycomb"}, expires_at=later)
        duo_design = Design.objects.create(name="Lotus", settings={"style": "duo"})
        black_design = Design.objects.create(name="Rose", settings={})
        duo_price = Price.objects.create(design=duo_design, frame=small)
        black_price = Price.objects.create(design=black_design, frame=small)
        moved_price = Price.objects.create(design=duo_design, frame=medium)
        count = black.count()

        executor = MigrationExecutor(connection)
        executor.migrate(self.AFTER)
        apps = executor.loader.project_state(self.AFTER).apps
        Frame = apps.get_model("honeycomb", "FrameSize")
        Quote = apps.get_model("honeycomb", "HoneycombQuote")
        Price = apps.get_model("honeycomb", "HoneycombDesignPrice")
        Line = apps.get_model("catalog", "BomLine")
        self.assertEqual(Frame.objects.filter(style="duo").count(), count)
        copy = Frame.objects.get(name="Small", shape="rect", style="duo")
        self.assertEqual((copy.product_id, copy.art_width_mm, copy.active, copy.stand_portrait_id),
                         (small.product_id, small.art_width_mm, small.active, small.product_id))
        self.assertEqual([(l.kind, l.name, l.source, l.sliced_3mf_key) for l in
                          Line.objects.filter(frame_size=copy).order_by("sort_order")],
                         [("component", "", "", ""), ("printed", "Back", "typed", "")])
        self.assertEqual(Frame.objects.get(pk=own.pk).art_width_mm, Decimal("170"))  # the panel's own is untouched
        self.assertEqual((Quote.objects.get(pk=duo_quote.pk).frame_id, Quote.objects.get(pk=black_quote.pk).frame_id),
                         (copy.pk, small.pk))
        self.assertEqual([Price.objects.get(pk=p.pk).frame_id for p in (duo_price, black_price, moved_price)],
                         [copy.pk, small.pk, own.pk])

        executor = MigrationExecutor(connection)
        executor.migrate(self.BEFORE)
        apps = executor.loader.project_state(self.BEFORE).apps
        self.assertEqual(apps.get_model("honeycomb", "FrameSize").objects.filter(style="duo").count(), 0)
        self.assertEqual(apps.get_model("honeycomb", "HoneycombQuote").objects.get(pk=duo_quote.pk).frame_id,
                         small.pk)
