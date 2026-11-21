from datetime import timedelta

from django.conf import settings
from django.test import TestCase
from django.utils import timezone

from apps.core import sync, tasks
from apps.core.models import IdempotencyKey, SyncEvent
from apps.core.tests.factories import make_user


class TaskSetupTests(TestCase):
    def test_eager_without_broker(self):
        self.assertFalse(settings.CELERY_BROKER_URL)
        self.assertTrue(settings.CELERY_TASK_ALWAYS_EAGER)

    def test_beat_schedule_names_real_tasks(self):
        from mstmakes.celery import app

        app.loader.import_default_modules()
        for name, entry in settings.CELERY_BEAT_SCHEDULE.items():
            self.assertIn(entry["task"], app.tasks, name)


class PurgeIdempotencyKeysTests(TestCase):
    def test_removes_only_keys_older_than_24_hours(self):
        user = make_user()
        for key, hours in (("old", 25), ("edge", 23), ("new", 0)):
            row = IdempotencyKey.objects.create(
                user=user, key=key, method="POST", path="/x/", request_hash="h", response_status=200
            )
            IdempotencyKey.objects.filter(pk=row.pk).update(created_at=timezone.now() - timedelta(hours=hours))
        tasks.purge_idempotency_keys.delay()  # eager: runs right here
        self.assertEqual(sorted(IdempotencyKey.objects.values_list("key", flat=True)), ["edge", "new"])


class SyncEventTaskTests(TestCase):
    def setUp(self):
        self.calls = []
        self.should_fail = {"flaky": False, "broken": True}
        for source in ("flaky", "broken"):
            sync.register(source)(self.handler)
        self.addCleanup(lambda: [sync.HANDLERS.pop(s, None) for s in ("flaky", "broken")])

    def handler(self, event):
        self.calls.append(event.external_id)
        SyncEvent.objects.create(source="side-effect", external_id=f"from-{event.external_id}")
        if self.should_fail[event.source]:
            raise ValueError("carrier said no")

    def event(self, source, external_id, status=SyncEvent.Status.RECEIVED):
        return SyncEvent.objects.create(source=source, external_id=external_id, status=status)

    def test_apply_marks_applied_or_failed_and_rolls_back_failures(self):
        ok, bad = self.event("flaky", "e1"), self.event("broken", "e2")
        self.assertEqual(tasks.apply_sync_event.delay(ok.pk).get(), "applied")
        self.assertEqual(tasks.apply_sync_event.delay(bad.pk).get(), "failed")
        bad.refresh_from_db()
        self.assertIn("carrier said no", bad.error)
        # the failing handler's own writes were rolled back
        self.assertEqual(list(SyncEvent.objects.filter(source="side-effect").values_list("external_id", flat=True)),
                         ["from-e1"])
        # applying an applied event again does nothing
        tasks.apply_sync_event.delay(ok.pk)
        self.assertEqual(self.calls, ["e1", "e2"])

    def test_nightly_retry_applies_recovered_and_alerts_on_the_rest(self):
        recovered = self.event("flaky", "e1", SyncEvent.Status.FAILED)
        still_bad = self.event("broken", "e2", SyncEvent.Status.FAILED)
        orphan = self.event("nobody", "e3", SyncEvent.Status.FAILED)
        self.event("flaky", "e4", SyncEvent.Status.APPLIED)
        with self.assertLogs("apps.core.alerts", level="ERROR") as logs:
            result = tasks.retry_failed_sync_events.delay().get()
        self.assertEqual(result, {"retried": 3, "still_failed": 2})
        recovered.refresh_from_db()
        self.assertEqual((recovered.status, recovered.error), ("applied", ""))
        self.assertIn("Owner alert: 2 inbound event(s)", logs.output[0])
        self.assertIn(f"#{still_bad.pk} broken/e2", logs.output[0])
        orphan.refresh_from_db()
        self.assertIn("No handler registered", orphan.error)
        self.assertNotIn("e4", self.calls)

    def test_no_alert_when_nothing_fails(self):
        with self.assertNoLogs("apps.core.alerts", level="ERROR"):
            self.assertEqual(tasks.retry_failed_sync_events.delay().get(), {"retried": 0, "still_failed": 0})

    def test_missing_event(self):
        self.assertEqual(tasks.apply_sync_event.delay(999).get(), "missing")
