"""Applying inbound events (docs/06 "Webhooks and integrations": store, then apply).

Each source registers one handler that turns a stored SyncEvent into changes in our tables:

    @sync.register("shiprocket")
    def apply_tracking(event): ...

Webhooks store the event and queue `apply_sync_event` with `transaction.on_commit(...)`, so the
task never runs before the row exists. Events that are still `received` after a grace period
(broker down, worker died) are picked up by the nightly retry together with `failed` ones.
Handlers should still be safe to run again: the row lock below stops concurrent runs of the same
event, not a retry after a crash in the middle of a handler's external side effects.
"""
import logging

from django.db import IntegrityError, transaction

from .models import SyncEvent

log = logging.getLogger("apps.core.sync")
HANDLERS: dict = {}


def register(source: str):
    def decorator(fn):
        existing = HANDLERS.get(source)
        if existing is not None and existing is not fn:
            raise RuntimeError(f"A sync handler for {source!r} is already registered ({existing.__qualname__})")
        HANDLERS[source] = fn
        return fn

    return decorator


def apply_event(event: SyncEvent) -> SyncEvent:
    """Run the source's handler; mark the event `applied`, or `failed` with the error text.

    The row is re-read under a lock, so two workers (or a worker and the nightly retry) never
    apply the same event twice: the second one waits, then sees `applied` and does nothing.
    """
    with transaction.atomic():
        event = SyncEvent.objects.select_for_update().get(pk=event.pk)
        if event.status == SyncEvent.Status.APPLIED:
            return event
        handler = HANDLERS.get(event.source)
        if handler is None:
            event.status, event.error = SyncEvent.Status.FAILED, f"No handler registered for source {event.source!r}"
        else:
            try:
                with transaction.atomic():  # savepoint: a failing handler leaves no half-applied changes
                    handler(event)
                event.status, event.error = SyncEvent.Status.APPLIED, ""
            except Exception as exc:  # noqa: BLE001 - any failure is recorded and retried nightly
                log.warning("sync event %s (%s %s) failed: %s", event.pk, event.source, event.external_id, exc)
                event.status, event.error = SyncEvent.Status.FAILED, f"{type(exc).__name__}: {exc}"[:2000]
        event.save(update_fields=["status", "error", "updated_at"])
        return event


def record_event(source: str, external_id: str, payload: dict) -> SyncEvent | None:
    """Store an inbound message (status `received`). None when this (source, external id) is already applied.

    A repeat of an event that is still `received` or `failed` returns that event, so it is applied again.
    """
    existing = SyncEvent.objects.filter(source=source, external_id=external_id).first()
    if existing is None:
        try:
            with transaction.atomic():
                return SyncEvent.objects.create(source=source, external_id=external_id, payload_json=payload)
        except IntegrityError:  # the same event arrived twice at the same moment
            existing = SyncEvent.objects.get(source=source, external_id=external_id)
    return None if existing.status == SyncEvent.Status.APPLIED else existing
