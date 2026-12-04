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


@shared_task
def build_quote(quote_id: int, started: str) -> str:
    """Build every part of a priced piece (honeycomb queue: shapely, manifold3d, trimesh)."""
    return services.run_build(quote_id, started)


@shared_task
def slice_quote_parts(quote_id: int, started: str) -> str:
    """Slice the parts and fix the final price (slicer queue: the slicer binary)."""
    return services.run_slice_parts(quote_id, started)
