"""Read-only figures for GET /dashboard/: what to print, pack and reorder (docs/01 "Reorder signal").

Each section needs a permission, so a role sees only what it works with; cost figures need
core.view_costs (docs/03).
"""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, DecimalField, F, OuterRef, Subquery, Sum
from django.utils import timezone

from .permissions import VIEW_COSTS

REJECT_WINDOW = timedelta(days=30)

# the permission each section needs, in answer order
SECTION_PERMS = {
    "printing_now": "production.view_printbatch",
    "printers": "production.view_printbatch",
    "orders_by_status": "sales.view_salesorder",
    "ready_to_pack": "sales.ship_salesorder",  # the packing queue
    "low_stock": "production.view_printbatch",
    "low_spools": "production.view_printbatch",
    "reject_rate": "production.view_printbatch",
    "stock_value": VIEW_COSTS,
    "waste": VIEW_COSTS,
    "ledger": "production.view_printbatch",
    # #354: the period's sales, stock to act on, margin and pending work
    "sales": "sales.view_salesorder",
    "stock": "inventory.view_stocklot",
    "margin": VIEW_COSTS,
    "pending": "sales.view_salesorder",
    # #374: made-to-order orders being made, each with its print batches
    "orders_in_production": "production.view_printbatch",
}
ORDERS_IN_PRODUCTION_LIMIT = 20


def printing_now():
    """One row per print running now (a run that is printing), with its batch."""
    from apps.production.models import PrintRun

    runs = (PrintRun.objects.filter(status=PrintRun.Status.PRINTING)
            .select_related("printer", "batch__product").order_by("started_at", "id"))
    return [{"id": r.batch_id, "batch": r.batch.batch_no, "printer": r.printer.code, "product": r.batch.product.sku,
             "qty": r.batch.qty_planned, "started_at": r.started_at} for r in runs]


def printers():
    from apps.catalog.models import Printer

    return [{"printer": p.code, "status": p.status}
            for p in Printer.objects.filter(active=True).order_by("code")]


def orders_by_status():
    from apps.sales.models import SalesOrder

    counts = dict(SalesOrder.objects.values_list("status").annotate(n=Count("id")).values_list("status", "n"))
    return {status: counts.get(status, 0) for status in SalesOrder.Status.values}


def ready_to_pack():
    from apps.sales.models import SalesOrder

    return SalesOrder.objects.filter(status=SalesOrder.Status.READY).count()


def suggest_print(reorder_level: int, available: int) -> int:
    """Print enough to reach twice the reorder level, so the alert does not come back straight away.
    Only called below the level, so the answer is always more than the level itself."""
    return 2 * reorder_level - available


def low_stock(with_cost=False):
    from apps.catalog.models import Product
    from apps.inventory.models import StockLot
    from apps.inventory.services import available_by_product

    products = list(Product.objects.filter(active=True, deleted_at__isnull=True, reorder_level__gt=0,
                                           tracking_level=Product.Tracking.BATCH).order_by("sku"))
    available = available_by_product({p.pk for p in products})
    low = [p for p in products if available[p.pk] < p.reorder_level]
    costs = {}
    if with_cost and low:
        # the newest lot's unit cost (one subquery, only for the low products), as a guide to the next print
        newest = StockLot.objects.filter(product=OuterRef("pk")).order_by("-created_at", "-id").values("unit_cost")[:1]
        costs = dict(Product.objects.filter(pk__in=[p.pk for p in low])
                     .annotate(cost=Subquery(newest, output_field=DecimalField(max_digits=12, decimal_places=2)))
                     .values_list("pk", "cost"))
    rows = []
    for p in low:
        have = available[p.pk]
        row = {"product": p.sku, "name": p.name, "available": have, "reorder_level": p.reorder_level,
               "print_more": suggest_print(p.reorder_level, have)}
        if with_cost:
            cost = costs.get(p.pk)
            row["unit_cost"] = str(Decimal(cost).quantize(Decimal("0.01"))) if cost is not None else None
        rows.append(row)
    return rows


def low_spools():
    from apps.catalog.models import FilamentSpool

    from .services import DEFAULTS, get_setting, parse_setting

    try:
        threshold = Decimal(parse_setting("spool_low_grams", get_setting("spool_low_grams")))
    except ValueError:  # a bad stored value must not break the dashboard
        threshold = Decimal(DEFAULTS["spool_low_grams"])
    # an empty spool is used up, not "about to run out"
    spools = FilamentSpool.objects.filter(grams_left__gt=0, grams_left__lt=threshold).order_by("grams_left", "id")
    return [{"spool": s.pk, "material": s.material, "colour": s.colour, "grams_left": str(s.grams_left)}
            for s in spools]


def reject_rate(now=None):
    """Rejected pieces per printer, over the QC'd runs that ended in the window (in pieces, by the run's
    printer)."""
    from apps.production.models import PrintRunLine

    since = (now or timezone.now()) - REJECT_WINDOW
    totals: dict = {}
    for r in (PrintRunLine.objects.filter(run__status="qc_done", run__ended_at__gte=since)
              .values(printer__code=F("run__printer__code"))
              .annotate(batches=Count("run__batch", distinct=True), good=Sum("qty_good"), rejected=Sum("qty_rejected"))):
        totals[r["printer__code"]] = r
    rows = [totals[k] for k in sorted(totals)]
    result = []
    for r in rows:
        total = (r["good"] or 0) + (r["rejected"] or 0)
        pct = (Decimal(r["rejected"] or 0) * 100 / total).quantize(Decimal("0.1")) if total else Decimal("0.0")
        result.append({"printer": r["printer__code"], "batches": r["batches"], "good": r["good"] or 0,
                       "rejected": r["rejected"] or 0, "reject_pct": str(pct)})
    return result


def ledger():
    """The last nightly ledger check: {"at", "count", "mismatch"}, or None before the first run."""
    from apps.inventory.services import last_ledger_check

    return last_ledger_check()


def stock_value():
    from apps.inventory.models import StockLot

    total = StockLot.objects.aggregate(v=Sum(F("on_hand") * F("unit_cost")))["v"] or Decimal("0")
    return str(Decimal(total).quantize(Decimal("0.01")))


def waste():
    """This month's waste: its total, the print cost and the share (docs/06)."""
    from apps.production.services import waste_report

    today = timezone.localdate()
    report = waste_report(today.replace(day=1), today)
    return {"from": report["from"], "total": report["total"], "print_cost": report["print_cost"],
            "share_pct": report["share_pct"]}


def orders_in_production(limit=ORDERS_IN_PRODUCTION_LIMIT, with_customer=False):
    """Confirmed and in-production orders with a made-to-order item, oldest first, each with the print batches
    of its units (lithophane and honeycomb), how many units wait for a batch and how many are still being
    prepared (docs/06). The customer's name only for those who see orders. Fixed queries."""
    from apps.fulfilment.models import LithophaneUnit
    from apps.honeycomb.models import HoneycombUnit
    from apps.production.models import PrintBatch
    from apps.production.services import HONEYCOMB, LITHOPHANE
    from apps.sales.models import SalesOrder

    active = (SalesOrder.objects.filter(status__in=("confirmed", "in_production"), items__product__tracking_level="unit")
              .distinct())
    orders = list(active.select_related("customer").order_by("placed_at", "id")[:limit])
    ids = [o.pk for o in orders]
    finished = ("qc_done", "done", "cancelled")
    # (order, batch, status, ready for a plate)
    units = [*((o, b, s, s in LITHOPHANE.plannable) for o, b, s in LithophaneUnit.objects
               .filter(order_item__order_id__in=ids).values_list("order_item__order_id", "batch_id", "status")),
             *((o, b, s, s in HONEYCOMB.plannable) for o, b, s in HoneycombUnit.objects
               .filter(order_item__order_id__in=ids).values_list("order_item__order_id", "batch_id", "status"))]
    batches = {b.pk: b for b in PrintBatch.objects.filter(pk__in={b for _o, b, _s, _r in units if b})
               .exclude(status=PrintBatch.Status.CANCELLED).select_related("product")
               .annotate(printers=Count("assignments"))}
    today = timezone.localdate()
    rows = []
    for order in orders:
        mine = [(b, s, ready) for o, b, s, ready in units if o == order.pk]
        on = {}
        for batch_id, _status, _ready in mine:
            if batch_id in batches:
                on[batch_id] = on.get(batch_id, 0) + 1
        rows.append({
            "id": order.pk, "order_no": order.order_no, "customer": order.customer.name if with_customer else None,
            "status": order.status,
            "placed_at": order.placed_at, "days": (today - timezone.localtime(order.placed_at).date()).days,
            "batches": [{"id": b.pk, "batch_no": b.batch_no, "product": b.product.sku, "units": on[b.pk],
                         "status": b.status, "has_printer": b.printers > 0}
                        for b in sorted((batches[i] for i in on), key=lambda b: b.pk)],
            # ready for a plate and on no open one: never planned, or rejected and waiting for a reprint
            "not_in_batch": sum(1 for b, s, ready in mine if ready
                                and not (b in batches and batches[b].status in ("planned", "in_progress"))),
            # not ready yet: a lithophane waiting for its photo or the customer's OK, a piece waiting for its build
            "preparing": sum(1 for b, s, ready in mine if not ready and s not in finished and s != "printing"),
        })
    return {"count": active.count(), "orders": rows}


# what the 10-second poll leaves out: figures that do not change by the second (#354)
SLOW_SECTIONS = {"sales", "stock", "margin", "pending", "waste"}


def dashboard_for(user, days: int = 30, live: bool = False) -> dict:
    from . import insights

    with_cost = user.has_perm(VIEW_COSTS)
    builders = {
        "printing_now": printing_now, "printers": printers, "orders_by_status": orders_by_status,
        "ready_to_pack": ready_to_pack, "low_stock": lambda: low_stock(with_cost=with_cost),
        "low_spools": low_spools, "reject_rate": reject_rate, "stock_value": stock_value, "ledger": ledger, "waste": waste,
        "sales": lambda: insights.sales(days), "stock": lambda: insights.stock(days),
        "margin": lambda: insights.margin(days), "pending": lambda: insights.pending(user),
        "orders_in_production": lambda: orders_in_production(with_customer=user.has_perm("sales.view_salesorder")),
    }
    return {name: builders[name]() for name, perm in SECTION_PERMS.items()
            if user.has_perm(perm) and not (live and name in SLOW_SECTIONS)}
