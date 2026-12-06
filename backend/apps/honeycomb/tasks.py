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


@shared_task
def build_unit(unit_id: int) -> str:
    """Build (again) a unit's print files from its own prepared image (honeycomb queue)."""
    return services.run_build_unit(unit_id)


@shared_task
def purge_honeycomb_photos() -> dict:
    """Nightly: delete honeycomb units' photos and the files made from them once their time is up."""
    return services.purge_unit_photos()


@shared_task
def prepare_design(design_id: int, request: int) -> str:
    """Prepare a ready-made design's artwork, then price it at every frame (honeycomb queue, as prepare_photo)."""
    return services.run_prepare_design(design_id, request)


@shared_task
def build_stand(size_id: int, orient: str, product_id: int) -> str:
    """Make a desk stand product's STL from its frame (honeycomb queue: manifold3d; #336)."""
    return services.run_build_stand(size_id, orient, product_id)
