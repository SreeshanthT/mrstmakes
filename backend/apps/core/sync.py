"""Applying inbound events (docs/06 "Webhooks and integrations": store, then apply).

Each source registers one handler that turns a stored SyncEvent into changes in our tables:

    @sync.register("shiprocket")
    def apply_tracking(event): ...

Handlers must be safe to run again for the same event (the nightly job retries failures).
"""
import logging

from django.db import transaction

from .models import SyncEvent

log = logging.getLogger("apps.core.sync")
HANDLERS: dict = {}


def register(source: str):
    def decorator(fn):
        HANDLERS[source] = fn
        return fn

    return decorator


def apply_event(event: SyncEvent) -> SyncEvent:
    """Run the source's handler; mark the event `applied`, or `failed` with the error text."""
    if event.status == SyncEvent.Status.APPLIED:
        return event
    handler = HANDLERS.get(event.source)
    if handler is None:
        event.status, event.error = SyncEvent.Status.FAILED, f"No handler registered for source {event.source!r}"
    else:
        try:
            with transaction.atomic():  # a failing handler leaves no half-applied changes
                handler(event)
            event.status, event.error = SyncEvent.Status.APPLIED, ""
        except Exception as exc:  # noqa: BLE001 - any failure is recorded and retried nightly
            log.warning("sync event %s (%s %s) failed: %s", event.pk, event.source, event.external_id, exc)
            event.status, event.error = SyncEvent.Status.FAILED, f"{type(exc).__name__}: {exc}"[:2000]
    event.save(update_fields=["status", "error", "updated_at"])
    return event
