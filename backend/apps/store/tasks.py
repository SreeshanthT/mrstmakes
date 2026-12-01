"""Background jobs of the store app."""
import logging

from celery import shared_task

log = logging.getLogger(__name__)


@shared_task
def slice_quote(quote_id: int) -> None:
    """Build the quote's model from its photo, slice it and fix the final price. Filled in by #164; until
    then a submitted quote waits in `slicing`."""
    log.info("Quote %s is waiting for the slicer task (#164)", quote_id)
