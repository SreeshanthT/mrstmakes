"""Background jobs of the store app."""
from celery import shared_task

from . import services


@shared_task
def slice_quote(quote_id: int) -> str:
    """Slice a submitted quote and fix its price (docs/04). Runs on the `slicer` queue, on the worker that
    has the slicer (slicer/README.md); retries and failures are handled in the service."""
    return services.run_quote_slice(quote_id)


@shared_task
def purge_store_quotes() -> dict:
    """Nightly: delete expired, unpaid quotes with every file made from the customer's photo (docs/05)."""
    return services.purge_store_quotes()
