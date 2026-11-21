"""Background jobs of the fulfilment app. Scheduled in settings.CELERY_BEAT_SCHEDULE."""
from celery import shared_task

from . import services


@shared_task
def purge_lithophane_photos() -> dict:
    """Nightly: delete customer photos whose retention time is up (docs/05, photo_deleted_at)."""
    return services.purge_lithophane_photos()
