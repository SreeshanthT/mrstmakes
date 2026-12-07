"""honeycomb/0016-0017 (#336): frames link stand products, and designs priced with the old in-piece stand go off
sale until priced again."""
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

BEFORE = [("honeycomb", "0015_price_steps")]
AFTER = [("honeycomb", "0017_stand_designs_off_sale")]


class StandMigrationTests(TransactionTestCase):
    # restore the seeded rows for the tests after this one (no available_apps: see test_wall_mount_migration)
    serialized_rollback = True

    def tearDown(self):
        MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def test_designs_at_all_black_frames_go_off_sale(self):
        executor = MigrationExecutor(connection)
        executor.migrate(BEFORE)
        apps = executor.loader.project_state(BEFORE).apps
        Frame = apps.get_model("honeycomb", "FrameSize")
        Design = apps.get_model("honeycomb", "HoneycombDesign")
        Price = apps.get_model("honeycomb", "HoneycombDesignPrice")
        black = Frame.objects.filter(style="honeycomb").first()
        duo = Frame.objects.exclude(style="honeycomb").first()
        self.assertIsNotNone(black)
        self.assertIsNotNone(duo)
        with_stand = Design.objects.create(name="Old", status="ready", published=True, featured=True)
        Price.objects.create(design=with_stand, frame=black)
        other = Design.objects.create(name="Duo", status="ready", published=True)
        Price.objects.create(design=other, frame=duo)

        executor = MigrationExecutor(connection)
        executor.migrate(AFTER)
        apps = executor.loader.project_state(AFTER).apps
        Design = apps.get_model("honeycomb", "HoneycombDesign")
        self.assertEqual(Design.objects.filter(pk=with_stand.pk).values_list("published", "featured").get(),
                         (False, False))
        self.assertTrue(Design.objects.get(pk=other.pk).published)
        frame = apps.get_model("honeycomb", "FrameSize").objects.get(pk=black.pk)
        self.assertEqual((frame.stand_portrait_id, frame.stand_landscape_id), (None, None))
