"""The dashboard's sales, stock, margin and pending sections (#354): read-only aggregates over a period of IST days.

A sale is an order that went ahead: confirmed, in production, ready, shipped or delivered. A `new` order waits for its
payment or its confirmation; cancelled and returned orders are left out. Revenue is the order total (GST and shipping
included); the by-kind, top-product and margin figures use the items' value (qty x unit price, GST excluded).
"""
import datetime
from decimal import Decimal

from django.db.models import Case, Count, DecimalField, F, Min, Q, Sum, Value, When
from django.db.models.functions import TruncDate
from django.utils import timezone

from .dates import FIRST_DAY
from .exceptions import DomainError

PERIODS = (7, 30, 90)
DEFAULT_PERIOD = 30
SOLD = ("confirmed", "in_production", "ready", "shipped", "delivered")
LIST_LIMIT = 20
TOP = 5
MONEY = DecimalField(max_digits=16, decimal_places=2)


def period_days(params) -> int:
    value = (params.get("days") or "").strip()
    if not value:
        return DEFAULT_PERIOD
    if value not in {str(p) for p in PERIODS}:
        raise DomainError("validation_error", "Some inputs are not valid", {"days": ["Use 7, 30 or 90."]},
                          status_code=400)
    return int(value)


def _midnight(day: datetime.date) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time.min))


def window(days: int, today: datetime.date | None = None) -> dict:
    """The period's IST days: today, the period (`days` days ending today) and the same length before it."""
    today = today or timezone.localdate()
    first = today - datetime.timedelta(days=days - 1)
    return {"today": today, "first": first, "previous_first": first - datetime.timedelta(days=days),
            "start": _midnight(first), "previous_start": _midnight(first - datetime.timedelta(days=days)),
            "today_start": _midnight(today), "end": _midnight(today + datetime.timedelta(days=1))}


def _money(value) -> str:
    return str(Decimal(value or 0).quantize(Decimal("0.01")))


def _value():
    return F("qty") * F("unit_price")


def sales(days: int, today=None) -> dict:
    """Totals for today, the period and the one before; per day; by channel; by kind; the best sellers."""
    from apps.catalog.models import Product
    from apps.sales.models import OrderItem, SalesOrder

    w = window(days, today)
    sold = SalesOrder.objects.filter(status__in=SOLD)
    bounds = {"today": (w["today_start"], w["end"]), "period": (w["start"], w["end"]),
              "previous": (w["previous_start"], w["start"])}
    spans = {k: Q(placed_at__gte=a, placed_at__lt=b) for k, (a, b) in bounds.items()}
    item_spans = {k: Q(order__placed_at__gte=a, order__placed_at__lt=b) for k, (a, b) in bounds.items()}
    orders = sold.filter(placed_at__gte=w["previous_start"], placed_at__lt=w["end"]).aggregate(
        **{f"{k}_orders": Count("id", filter=q) for k, q in spans.items()},
        **{f"{k}_revenue": Sum("total", filter=q) for k, q in spans.items()},
    )
    items = OrderItem.objects.filter(order__status__in=SOLD)
    units = items.filter(order__placed_at__gte=w["previous_start"], order__placed_at__lt=w["end"]).aggregate(
        **{k: Sum("qty", filter=q) for k, q in item_spans.items()})
    totals = {k: {"orders": orders[f"{k}_orders"], "units": units[k] or 0, "revenue": _money(orders[f"{k}_revenue"])}
              for k in spans}

    per_day = {r["day"]: r for r in sold.filter(spans["period"])
               .annotate(day=TruncDate("placed_at", tzinfo=timezone.get_current_timezone()))
               .values("day").annotate(orders=Count("id"), revenue=Sum("total"))}
    daily = []
    for n in range(days):
        day = w["first"] + datetime.timedelta(days=n)
        row = per_day.get(day, {})
        daily.append({"date": day.isoformat(), "orders": row.get("orders", 0), "revenue": _money(row.get("revenue"))})

    by_channel = [{"channel": r["channel__code"], "orders": r["orders"], "revenue": _money(r["revenue"])}
                  for r in sold.filter(spans["period"]).values("channel__code")
                  .annotate(orders=Count("id"), revenue=Sum("total")).order_by("-revenue", "channel__code")]

    in_period = items.filter(item_spans["period"])
    # by the product, as confirm_order makes its units: a WhatsApp lithophane has no web quote
    kind = Case(
        When(product__tracking_level=Product.Tracking.BATCH, then=Value("stocked")),
        When(product__category=Product.Category.HONEYCOMB, then=Value("honeycomb")),
        default=Value("lithophane"),
    )
    by_kind = [{"kind": r["kind"], "units": r["units"], "value": _money(r["value"])}
               for r in in_period.annotate(kind=kind).values("kind")
               .annotate(units=Sum("qty"), value=Sum(_value(), output_field=MONEY)).order_by("-value", "kind")]
    top = [{"product": r["product"], "sku": r["product__sku"], "name": r["product__name"], "units": r["units"],
            "value": _money(r["value"])}
           for r in in_period.values("product", "product__sku", "product__name")
           .annotate(units=Sum("qty"), value=Sum(_value(), output_field=MONEY))
           .order_by("-units", "-value", "product__sku")[:TOP]]
    return {"days": days, "from": w["first"].isoformat(), "to": w["today"].isoformat(), **totals,
            "daily": daily, "by_channel": by_channel, "by_kind": by_kind, "top_products": top}


def stock(days: int, today=None) -> dict:
    """Stocked products that are out, never stocked, or in stock but not selling in the period."""
    from apps.catalog.models import Product
    from apps.inventory.models import StockLot
    from apps.inventory.services import available_by_product
    from apps.sales.models import OrderItem

    w = window(days, today)
    products = list(Product.objects.filter(active=True, deleted_at__isnull=True,
                                           tracking_level=Product.Tracking.BATCH).order_by("sku"))
    ids = {p.pk for p in products}
    available = available_by_product(ids)
    stocked = set(StockLot.objects.filter(product_id__in=ids).values_list("product_id", flat=True).distinct())
    selling = set(OrderItem.objects.filter(order__status__in=SOLD, order__placed_at__gte=w["start"],
                                           order__placed_at__lt=w["end"], product_id__in=ids)
                  .values_list("product_id", flat=True).distinct())

    def row(p):
        return {"product": p.pk, "sku": p.sku, "name": p.name, "available": available[p.pk],
                "in_shop": p.shop_published}

    lists = {
        "out_of_stock": [p for p in products if p.pk in stocked and available[p.pk] <= 0],
        "never_stocked": [p for p in products if p.pk not in stocked],
        "not_selling": [p for p in products if available[p.pk] > 0 and p.pk not in selling],
    }
    # listed in the shop first: those are what customers see as sold out
    return {name: {"count": len(found), "rows": [row(p) for p in sorted(found, key=lambda p: (not p.shop_published,
                                                                                             p.sku))[:LIST_LIMIT]]}
            for name, found in lists.items()}


def margin(days: int, today=None) -> dict:
    """The period's sold items: their value against the cost of goods known so far (set when shipped), and waste."""
    from apps.production.services import waste_report
    from apps.sales.models import OrderItem

    w = window(days, today)
    costed = Q(unit_cost__isnull=False)
    sums = OrderItem.objects.filter(order__status__in=SOLD, order__placed_at__gte=w["start"],
                                    order__placed_at__lt=w["end"]).aggregate(
        value=Sum(_value(), output_field=MONEY),
        costed_value=Sum(_value(), filter=costed, output_field=MONEY),
        cost=Sum(F("qty") * F("unit_cost"), filter=costed, output_field=MONEY),
    )
    value, costed_value, cost = (Decimal(sums[k] or 0) for k in ("value", "costed_value", "cost"))
    gross = costed_value - cost
    waste = waste_report(max(w["first"], FIRST_DAY), w["today"])
    return {
        "value": _money(value), "costed_value": _money(costed_value), "cost": _money(cost), "gross_margin": _money(gross),
        "margin_pct": str((gross / costed_value * 100).quantize(Decimal("0.1"))) if costed_value else None,
        "costed_pct": str((costed_value / value * 100).quantize(Decimal("0.1"))) if value else None,
        "waste": waste["total"], "waste_share_pct": waste["share_pct"],
    }


def pending(user) -> dict:
    """New orders by what they wait for, and made-to-order units still to make (by the user's permissions).

    `unpaid`: a website order paid online, not paid yet (the customer's step). `to_collect`: a website order to be paid
    offline, not paid yet (staff collect the money and Record payment, which confirms it). `to_confirm`: the rest, paid
    or entered by staff, for staff to confirm."""
    from apps.sales.models import SalesOrder

    new = SalesOrder.objects.filter(status=SalesOrder.Status.NEW)
    pending = Q(payment_status=SalesOrder.Payment.PENDING)
    buckets = {"unpaid": pending & Q(payment_mode=SalesOrder.Mode.RAZORPAY),
               "to_collect": pending & Q(payment_mode=SalesOrder.Mode.OFFLINE)}
    buckets["to_confirm"] = ~(buckets["unpaid"] | buckets["to_collect"])
    sums = new.aggregate(**{f"{k}_count": Count("id", filter=q) for k, q in buckets.items()},
                         **{f"{k}_oldest": Min("placed_at", filter=q) for k, q in buckets.items()})
    out = {k: {"count": sums[f"{k}_count"], "oldest": sums[f"{k}_oldest"]} for k in buckets}
    active = ("confirmed", "in_production")
    if user.has_perm("fulfilment.view_lithophaneunit"):
        from apps.fulfilment.models import LithophaneUnit

        out["lithophane_units"] = dict(
            LithophaneUnit.objects.filter(order_item__order__status__in=active)
            .exclude(status__in=["qc_done", "rejected"]).values_list("status").annotate(n=Count("id")).order_by())
    if user.has_perm("honeycomb.view_honeycombunit"):
        from apps.honeycomb.models import HoneycombUnit

        out["honeycomb_units"] = dict(
            HoneycombUnit.objects.filter(order_item__order__status__in=active)
            .exclude(status__in=["done", "cancelled"]).values_list("status").annotate(n=Count("id")).order_by())
    return out
