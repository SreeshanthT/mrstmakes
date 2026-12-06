"""Three honeycomb products (#327): each style has its own frames; the desk stand's typed grams and minutes and black
& white's AMS allowance are in its prices. The engine builds for real; the slicer is mocked."""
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

    def copy(self, frame, style, **extra):
        res = self.client.post(f"{URL}{frame.pk}/copy/", {"style": style, **extra}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        return FrameSize.objects.get(pk=res.data["id"])

    def estimate(self, frame, orient="portrait", **body):
        return self.client.post(f"{BASE}estimate/", {"frame": frame.pk, "orient": orient, **body}, format="json")


class FrameRuleTests(ProductFixture):
    def test_a_desk_stand_frame_is_offered_only_with_its_stand(self):
        FrameSize.objects.filter(pk=self.small.pk).update(stand_grams=None, stand_minutes=None)
        self.small.refresh_from_db()
        self.assertIn("stand", services.offer_problem(self.small))
        self.assertNotIn(self.small.pk, [f["id"] for f in self.client.get(f"{BASE}options/").data["frames"]])
        self.assertEqual(self.estimate(frame=self.small, **self.stats(self.small)).status_code, 404)
        res = self.client.get(f"{URL}{self.small.pk}/").data
        self.assertEqual((res["problem"], res["stand_grams"]), (None, None))
        self.assertIn("stand", res["offer_problem"])
        res = self.client.patch(f"{URL}{self.small.pk}/", {"stand_grams": "31.5", "stand_minutes": 48},
                                format="json")
        self.assertEqual((res.status_code, res.data["stand_grams"], res.data["offer_problem"]), (200, "31.50", None))

    def test_stand_and_style_rules(self):
        duo = self.copy(self.small, "duo")
        for frame, body, field in ((duo, {"stand_grams": "10", "stand_minutes": 5}, "stand_grams"),
                                   (self.small, {"stand_grams": None}, "stand_grams"),
                                   (self.small, {"stand_grams": "-1"}, "stand_grams"),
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
        self.assertEqual((duo.name, duo.style, duo.product_id, duo.art_width_mm, duo.stand_grams),
                         ("Small B&W", "duo", self.small.product_id, self.small.art_width_mm, None))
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

    def test_a_stand_change_prices_the_designs_at_the_frame_again(self):
        from apps.honeycomb.models import HoneycombDesign, HoneycombDesignPrice

        ready = HoneycombDesign.objects.create(name="Lotus", status="ready")
        draft = HoneycombDesign.objects.create(name="Rose")
        for design in (ready, draft):
            HoneycombDesignPrice.objects.create(design=design, frame=self.small)
        with mock.patch.object(services, "reprice_design") as reprice:
            self.client.patch(f"{URL}{self.small.pk}/", {"sort_order": 7}, format="json")
            reprice.assert_not_called()  # nothing the price depends on
            res = self.client.patch(f"{URL}{self.small.pk}/", {"stand_grams": "40", "stand_minutes": 60},
                                    format="json")
        self.assertEqual(res.status_code, 200, res.data)
        reprice.assert_called_once_with(actor=mock.ANY, design_id=ready.pk)

    def test_a_test_slice_needs_the_stand(self):
        FrameSize.objects.filter(pk=self.small.pk).update(stand_grams=None, stand_minutes=None)
        res = self.client.post(f"{URL}{self.small.pk}/test-slice/")
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["stand_grams"]))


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

    def test_the_stand_is_in_the_estimate(self):
        body = self.stats(self.small)
        bare = Decimal(self.estimate(self.small, **body).data["price"])
        FrameSize.objects.filter(pk=self.small.pk).update(stand_grams=Decimal("60"), stand_minutes=90)
        self.small.refresh_from_db()
        cache.clear()
        with_stand = services.checked_estimate(self.small, "portrait", lattice_mm2=Decimal(body["lattice_mm2"]),
                                               wall_mm=Decimal(body["wall_mm"]))
        self.assertEqual(Decimal(self.estimate(self.small, **body).data["price"]), with_stand["price"])
        self.assertGreater(with_stand["price"], bare)
        self.assertEqual(with_stand["price"], quote_price(grams=with_stand["grams"], minutes=with_stand["minutes"],
                                                          parts=self.small)["suggested_price"])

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

    def test_the_exact_price_adds_the_typed_stand_without_slicing_it(self):
        FrameSize.objects.filter(pk=self.small.pk).update(stand_grams=Decimal("10"), stand_minutes=5)
        self.small.refresh_from_db()
        quote = self.ready_quote()
        res, sliced = self.price(quote)
        self.assertEqual(res.status_code, 202, res.data)
        quote.refresh_from_db()
        self.assertEqual(quote.status, "priced", quote.failure_reason)
        self.assertEqual(sliced.call_count, 1)  # the piece; the stand is typed, not sliced
        self.assertEqual((quote.final_grams, quote.final_minutes), (Decimal("50.00"), 105))
        self.assertEqual(list(quote.sliced_keys), [n for n in quote.sliced_keys if not n.endswith("_stand.stl")])

    def test_a_wall_piece_without_a_stand_file_adds_no_stand(self):
        # a piece sold as wall art before the stand (#326 "mount": "wall") is built without _stand.stl
        FrameSize.objects.filter(pk=self.small.pk).update(stand_grams=Decimal("10"), stand_minutes=5)
        self.small.refresh_from_db()
        real = engine.build_parts

        def wall_piece(la, settings, spec, label):
            return real(la, {**settings, "mount": "wall"}, spec, label)

        quote = self.ready_quote()
        with mock.patch.object(engine, "build_parts", side_effect=wall_piece):
            res, _ = self.price(quote)
        self.assertEqual(res.status_code, 202, res.data)
        quote.refresh_from_db()
        self.assertEqual(quote.status, "priced", quote.failure_reason)
        self.assertEqual((quote.final_grams, quote.final_minutes), (Decimal("40.00"), 100))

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
