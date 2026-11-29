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
}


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
    """Rejected pieces per printer, over the QC'd runs that ended in the window (P1.8: in pieces, by the
    run's printer; older batches count through their mirrored runs)."""
    from apps.production.models import PrintBatch, PrintRunLine

    since = (now or timezone.now()) - REJECT_WINDOW
    totals: dict = {}
    for r in (PrintRunLine.objects.filter(run__status="qc_done", run__ended_at__gte=since)
              .values(printer__code=F("run__printer__code"))
              .annotate(batches=Count("run__batch", distinct=True), good=Sum("qty_good"), rejected=Sum("qty_rejected"))):
        totals[r["printer__code"]] = r
    # a batch printed as a whole whose runs have no lines (a product with parts): its own counts
    for r in (PrintBatch.objects.filter(status=PrintBatch.Status.QC_DONE, ended_at__gte=since, printer__isnull=False)
              .exclude(runs__lines__isnull=False)
              .values("printer__code").annotate(batches=Count("id"), good=Sum("qty_good"), rejected=Sum("qty_rejected"))):
        row = totals.setdefault(r["printer__code"], {"printer__code": r["printer__code"], "batches": 0, "good": 0,
                                                    "rejected": 0})
        row["batches"] += r["batches"]
        row["good"] = (row["good"] or 0) + (r["good"] or 0)
        row["rejected"] = (row["rejected"] or 0) + (r["rejected"] or 0)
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


def dashboard_for(user) -> dict:
    with_cost = user.has_perm(VIEW_COSTS)
    builders = {
        "printing_now": printing_now, "printers": printers, "orders_by_status": orders_by_status,
        "ready_to_pack": ready_to_pack, "low_stock": lambda: low_stock(with_cost=with_cost),
        "low_spools": low_spools, "reject_rate": reject_rate, "stock_value": stock_value, "ledger": ledger, "waste": waste,
    }
    return {name: builders[name]() for name, perm in SECTION_PERMS.items() if user.has_perm(perm)}
