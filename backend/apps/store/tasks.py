"""Background jobs of the store app."""
from celery import shared_task

from . import services


@shared_task
def slice_quote(quote_id: int) -> str:
    """Slice a submitted quote and fix its price (docs/04). Runs on the `slicer` queue, on the worker that
    has the slicer (slicer/README.md); retries and failures are handled in the service."""
    return services.run_quote_slice(quote_id)
