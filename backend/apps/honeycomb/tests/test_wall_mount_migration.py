"""honeycomb/0012: quotes and units from before the desk stand (#326) stay wall pieces."""
import datetime

from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone

BEFORE = [("honeycomb", "0011_drop_addon_price")]
AFTER = [("honeycomb", "0012_mark_wall_pieces")]


class WallMountMigrationTests(TransactionTestCase):
    # restore the seeded rows (roles, frames, settings) for the tests after this one; no available_apps, so no
    # post_migrate runs before they are restored (it would make the roles first)
    serialized_rollback = True

    def tearDown(self):
        MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def test_honeycomb_rows_are_marked_wall_and_line_art_is_left(self):
        executor = MigrationExecutor(connection)
        executor.migrate(BEFORE)
        apps = executor.loader.project_state(BEFORE).apps
        Quote = apps.get_model("honeycomb", "HoneycombQuote")
        later = timezone.now() + datetime.timedelta(days=1)
        rows = {name: Quote.objects.create(settings=value, expires_at=later).pk for name, value in (
            ("honeycomb", {"style": "honeycomb", "detail": 4}), ("no style", {}), ("line", {"style": "line"}))}

        executor = MigrationExecutor(connection)
        executor.migrate(AFTER)
        Quote = executor.loader.project_state(AFTER).apps.get_model("honeycomb", "HoneycombQuote")
        got = {name: Quote.objects.get(pk=pk).settings.get("mount") for name, pk in rows.items()}
        self.assertEqual(got, {"honeycomb": "wall", "no style": "wall", "line": None})

        executor = MigrationExecutor(connection)
        executor.migrate(BEFORE)
        Quote = executor.loader.project_state(BEFORE).apps.get_model("honeycomb", "HoneycombQuote")
        self.assertFalse(any("mount" in Quote.objects.get(pk=pk).settings for pk in rows.values()))
