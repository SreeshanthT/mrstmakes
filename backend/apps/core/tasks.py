"""Background jobs of the core app. Scheduled in settings.CELERY_BEAT_SCHEDULE."""
import logging

from celery import shared_task

from . import idempotency, sync
from .models import SyncEvent

alerts = logging.getLogger("apps.core.alerts")  # ERROR here means: the Owner must look


@shared_task
def apply_sync_event(event_id: int) -> str:
    """Apply one stored inbound event (queued by the webhook right after storing it)."""
    event = SyncEvent.objects.filter(pk=event_id).first()
    if event is None:
        return "missing"
    return sync.apply_event(event).status


@shared_task
def retry_failed_sync_events() -> dict:
    """Nightly: retry every failed inbound event; alert the Owner about the ones that still fail."""
    retried, still_failed = 0, []
    for event in SyncEvent.objects.filter(status=SyncEvent.Status.FAILED).order_by("id"):
        retried += 1
        if sync.apply_event(event).status == SyncEvent.Status.FAILED:
            still_failed.append(event)
    if still_failed:
        alerts.error(
            "Owner alert: %d inbound event(s) still fail after the nightly retry: %s",
            len(still_failed),
            "; ".join(f"#{e.pk} {e.source}/{e.external_id}: {e.error[:200]}" for e in still_failed),
        )
    return {"retried": retried, "still_failed": len(still_failed)}


@shared_task
def purge_idempotency_keys() -> int:
    """Daily: drop Idempotency-Key rows older than 24 hours."""
    return idempotency.purge_expired_keys()
