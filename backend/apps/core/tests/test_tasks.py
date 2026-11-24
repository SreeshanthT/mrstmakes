from datetime import timedelta

from django.conf import settings
from django.test import TestCase, override_settings
from django.utils import timezone

from mstmakes.celery import app as celery_app

from apps.core import sync, tasks
from apps.core.models import IdempotencyKey, SyncEvent
from apps.core.tests.factories import make_user


class EagerTestCase(TestCase):
    """Run tasks inline even when the developer's shell has CELERY_BROKER_URL set."""

    def setUp(self):
        super().setUp()
        old = celery_app.conf.task_always_eager, celery_app.conf.task_eager_propagates
        celery_app.conf.task_always_eager = celery_app.conf.task_eager_propagates = True
        self.addCleanup(lambda: setattr(celery_app.conf, "task_always_eager", old[0]))
        self.addCleanup(lambda: setattr(celery_app.conf, "task_eager_propagates", old[1]))


class TaskSetupTests(TestCase):
    def test_eager_when_no_broker(self):
        if not settings.CELERY_BROKER_URL:
            self.assertTrue(settings.CELERY_TASK_ALWAYS_EAGER)

    @override_settings(CELERY_TASK_ALWAYS_EAGER=True, CELERY_ALLOW_EAGER=False)
    def test_eager_in_production_raises_owner_alert(self):
        from mstmakes.celery import warn_if_eager_in_production

        with self.assertLogs("apps.core.alerts", level="ERROR") as logs:
            warn_if_eager_in_production()
        self.assertIn("CELERY_BROKER_URL is not set", logs.output[0])

    @override_settings(CELERY_TASK_ALWAYS_EAGER=True, CELERY_ALLOW_EAGER=True)
    def test_eager_allowed_is_quiet(self):
        from mstmakes.celery import warn_if_eager_in_production

        with self.assertNoLogs("apps.core.alerts", level="ERROR"):
            warn_if_eager_in_production()

    def test_second_handler_for_a_source_refused(self):
        def one(event):
            pass

        def two(event):
            pass

        sync.register("dup-source")(one)
        self.addCleanup(sync.HANDLERS.pop, "dup-source", None)
        sync.register("dup-source")(one)  # the same function again is fine (module re-import)
        with self.assertRaises(RuntimeError):
            sync.register("dup-source")(two)

    def test_beat_schedule_names_real_tasks(self):
        from mstmakes.celery import app

        app.loader.import_default_modules()
        for name, entry in settings.CELERY_BEAT_SCHEDULE.items():
            self.assertIn(entry["task"], app.tasks, name)


class PurgeIdempotencyKeysTests(EagerTestCase):
    def test_removes_only_keys_older_than_24_hours(self):
        user = make_user()
        for key, hours in (("old", 25), ("edge", 23), ("new", 0)):
            row = IdempotencyKey.objects.create(
                user=user, key=key, method="POST", path="/x/", request_hash="h", response_status=200
            )
            IdempotencyKey.objects.filter(pk=row.pk).update(created_at=timezone.now() - timedelta(hours=hours))
        tasks.purge_idempotency_keys.delay()  # eager: runs right here
        self.assertEqual(sorted(IdempotencyKey.objects.values_list("key", flat=True)), ["edge", "new"])


class SyncEventTaskTests(EagerTestCase):
    def setUp(self):
        super().setUp()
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

    def test_stuck_received_events_are_retried_after_grace_period(self):
        from datetime import timedelta as td

        stuck, fresh = self.event("flaky", "s1"), self.event("flaky", "s2")
        SyncEvent.objects.filter(pk=stuck.pk).update(received_at=timezone.now() - td(minutes=20))
        self.assertEqual(tasks.retry_failed_sync_events.delay().get(), {"retried": 1, "still_failed": 0})
        stuck.refresh_from_db()
        fresh.refresh_from_db()
        self.assertEqual((stuck.status, fresh.status), ("applied", "received"))

    def test_stale_object_does_not_apply_twice(self):
        event = self.event("flaky", "e9")
        stale_copy = SyncEvent.objects.get(pk=event.pk)
        sync.apply_event(event)
        sync.apply_event(stale_copy)  # still says `received` in memory; the locked re-read says `applied`
        self.assertEqual(self.calls, ["e9"])

    def test_no_alert_when_nothing_fails(self):
        with self.assertNoLogs("apps.core.alerts", level="ERROR"):
            self.assertEqual(tasks.retry_failed_sync_events.delay().get(), {"retried": 0, "still_failed": 0})

    def test_missing_event(self):
        self.assertEqual(tasks.apply_sync_event.delay(999).get(), "missing")
