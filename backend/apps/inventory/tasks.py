"""Background jobs of the inventory app. Scheduled in settings.CELERY_BEAT_SCHEDULE."""
from celery import shared_task

from . import services


@shared_task
def check_stock_ledger() -> int:
    """Nightly: the ledger check from docs/05. Returns the number of mismatching lots."""
    return len(services.run_ledger_check())
