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


@shared_task
def cancel_unpaid_store_orders() -> dict:
    """Nightly: cancel website orders unpaid after 24 h and let their photos go (docs/04)."""
    return services.cancel_unpaid_store_orders()


RETRY_SECONDS = (60, 300, 900)


def _send_with_retries(task, order_id: int, kind: str) -> str:
    """A failure is retried 3 times, then the Owner is told."""
    import logging

    label = services.ORDER_EMAILS[kind][2]
    try:
        return services.send_order_email(order_id, kind)
    except Exception as exc:  # noqa: BLE001 - SMTP, network, DNS: try again later
        # without a broker (eager) there is nobody to retry later: a retry would raise into the caller
        if task.request.is_eager or task.request.retries >= task.max_retries:
            logging.getLogger("apps.core.alerts").error(
                "Owner alert: the %s of order id %s could not be sent (%s); tell the customer",
                label, order_id, type(exc).__name__)  # the class only: an SMTP refusal names the address
            return "failed"
        logging.getLogger(__name__).warning("The %s of order id %s failed, retrying: %s", label, order_id, exc)
        raise task.retry(exc=exc, countdown=RETRY_SECONDS[task.request.retries]) from exc


@shared_task(bind=True, max_retries=len(RETRY_SECONDS))
def send_order_confirmation(self, order_id: int) -> str:
    """Email the customer once a website order is paid (queued after the payment commits, so the webhook
    never waits on the mail server)."""
    return _send_with_retries(self, order_id, "confirmation")


@shared_task(bind=True, max_retries=len(RETRY_SECONDS))
def send_order_received(self, order_id: int) -> str:
    """Email the customer that an offline order was placed and how payment works (queued after it commits)."""
    return _send_with_retries(self, order_id, "received")


@shared_task
def slice_design(slice_id: int, request: int | None = None) -> str:
    """Slice a ready-made design at one size (docs/06). Runs on the `slicer` queue, like quotes. `request` is
    the slice request it was queued for: a newer request makes this run drop its result."""
    return services.run_design_slice(slice_id, request)
