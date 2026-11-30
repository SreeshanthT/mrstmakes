import importlib

from django.apps import apps as django_apps
from django.contrib.auth.models import Group, Permission
from django.test import TestCase

from apps.core.models import AuditLog


class SupportChannelMigrationTests(TestCase):
    def test_migration_adds_the_view_and_keeps_the_owners_edits(self):
        migration = importlib.import_module("apps.sales.migrations.0005_support_view_channel")
        group = Group.objects.get(name="Support")
        view = Permission.objects.get(content_type__app_label="sales", codename="view_channel")
        extra = Permission.objects.get(codename="view_printbatch")
        group.permissions.remove(view)
        group.permissions.add(extra)
        AuditLog.objects.all().delete()
        migration.forwards(django_apps, None)
        self.assertTrue({view, extra} <= set(group.permissions.all()))
        self.assertEqual(AuditLog.objects.filter(table_name="auth_group", row_id=str(group.pk)).count(), 1)
        migration.forwards(django_apps, None)  # already there: no second audit row
        self.assertEqual(AuditLog.objects.filter(table_name="auth_group", row_id=str(group.pk)).count(), 1)
        migration.backwards(django_apps, None)
        self.assertNotIn(view, set(group.permissions.all()))
        self.assertIn(extra, set(group.permissions.all()))
