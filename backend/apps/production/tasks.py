from celery import shared_task

from . import profiles


@shared_task
def import_slicer_preset(import_id: int) -> str:
    """Turn an uploaded Bambu Studio preset into a slicer profile (docs/06). Runs on the `slicer` queue: the
    system presets its `inherits` chain points at ship with the slicer."""
    return profiles.run_import(import_id)
