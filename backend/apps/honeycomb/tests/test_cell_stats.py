"""The instant estimate's inputs (engine.cell_stats; #243): from the cells and frame polygons only."""
import math

from django.test import SimpleTestCase

from apps.honeycomb import engine
from apps.honeycomb.engine import Cell


class CellStatsTests(SimpleTestCase):
    def test_one_ring_cell_in_a_rectangle(self):
        spec = engine.make_spec("rect", 100, 120, 10)
        inside, outside = Cell(50, 60, 2.0, 1.5), Cell(-20, 60, 2.0, 1.0)
        stats = engine.cell_stats([inside, outside], spec)
        hexa = lambda r: 3 * math.sqrt(3) / 2 * r * r  # noqa: E731
        self.assertEqual(stats["cells"], 1)  # the one outside the art is not counted
        self.assertAlmostEqual(stats["lattice_mm2"], hexa(2.0) - hexa(1.5), places=1)
        self.assertAlmostEqual(stats["frame_mm2"], 120 * 140 - 100 * 120, places=1)
        self.assertAlmostEqual(stats["wall_mm"], 6 * 1.5 + 2 * (120 + 140), places=1)

    def test_a_solid_cell_has_no_hole_edge(self):
        spec = engine.make_spec("hexagon", 180, 208, 12)
        stats = engine.cell_stats([Cell(90, 104, 3.0, 0.0)], spec)
        self.assertAlmostEqual(stats["lattice_mm2"], 3 * math.sqrt(3) / 2 * 9, places=1)
        self.assertAlmostEqual(stats["wall_mm"], round(sum(
            math.dist(spec["outer_poly"][i - 1], spec["outer_poly"][i]) for i in range(6)), 1), places=1)

    def test_more_detail_means_more_wall(self):
        from apps.honeycomb.tests.test_engine import prepared

        la = prepared()
        spec = engine.make_spec("rect", 180, 225, 12)
        coarse = engine.cell_stats(engine.make_cells(la, engine.clean_settings({"detail": 1}), spec), spec)
        fine = engine.cell_stats(engine.make_cells(la, engine.clean_settings({"detail": 5}), spec), spec)
        self.assertGreater(fine["cells"], coarse["cells"])
        self.assertGreater(fine["wall_mm"], coarse["wall_mm"])
        self.assertEqual(fine["frame_mm2"], coarse["frame_mm2"])
