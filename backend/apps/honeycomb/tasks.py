from celery import shared_task

from . import services


@shared_task
def prepare_photo(quote_id: int) -> str:
    """Cut the person out of a quote's photo (rembg) and store the prepared image (docs/honeycomb.md). Runs on the
    `honeycomb` queue, on the worker that has rembg and its model."""
    return services.run_prepare(quote_id)


@shared_task
def purge_honeycomb_quotes() -> dict:
    """Nightly: delete expired, never-ordered honeycomb quotes' files (docs/05 "honeycomb_quote")."""
    return services.purge_quotes()
