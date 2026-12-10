"""All sales rules. Views call these; webhooks and tasks can too."""
import datetime
import logging
from decimal import ROUND_HALF_UP, Decimal

from django.db import IntegrityError, transaction
from django.db.models import IntegerField, Max, Q, Sum
from django.db.models.functions import Cast, Substr
from django.forms.models import model_to_dict
from django.utils import timezone

from apps.catalog.models import Product
from apps.core import audit
from apps.core.exceptions import DomainError
from apps.core.services import get_decimal
from apps.inventory import services as inventory
from apps.inventory.models import StockLot, StockReservation

from .models import Channel, ChannelListing, Customer, OrderItem, SalesOrder

TWO = Decimal("0.01")
ORDER_PREFIX = "MST-"
FIRST_ORDER_NO = 10001
ORDER_NO_RETRIES = 5
MAX_AMOUNT = Decimal("9999999999.99")  # numeric(12,2)


def money(value) -> Decimal:
    return Decimal(value).quantize(TWO, rounding=ROUND_HALF_UP)


def _snapshot(obj, fields):
    data = model_to_dict(obj, fields=fields)
    return {k: str(v) if v is not None and not isinstance(v, (bool, int, dict, list)) else v for k, v in data.items()}


def _create(actor, model, table, **data):
    obj = model.objects.create(**data)
    obj.refresh_from_db()  # log the values as saved (e.g. Decimal 0.00, not the raw default 0)
    fields = [f.name for f in model._meta.concrete_fields if f.editable and not f.primary_key]
    audit.log(actor, "create", table, obj.pk, after=_snapshot(obj, fields))
    return obj


def _update(actor, model, table, pk, **changes):
    obj = model.objects.select_for_update().get(pk=pk)
    changes = {f: v for f, v in changes.items() if getattr(obj, f) != v}
    if not changes:
        return obj  # nothing changed: no save, no empty audit row
    before = _snapshot(obj, list(changes))
    for field, value in changes.items():
        setattr(obj, field, value)
    obj.save()
    audit.log(actor, "update", table, obj.pk, before=before, after=_snapshot(obj, list(changes)))
    return obj


@transaction.atomic
def create_channel(*, actor, **data) -> Channel:
    return _create(actor, Channel, "sales_channel", **data)


@transaction.atomic
def update_channel(*, actor, channel_id, **changes) -> Channel:
    return _update(actor, Channel, "sales_channel", channel_id, **changes)


def _duplicate_listing(product, channel):
    return DomainError(
        "duplicate_listing", f"{product.sku} already has a listing on {channel.code}",
        {"product": product.pk, "channel": channel.pk},
    )


@transaction.atomic
def create_listing(*, actor, product, channel, **data) -> ChannelListing:
    if not product.active or product.deleted_at is not None:
        raise DomainError("product_inactive", f"Product {product.sku} is not active", {"product": product.pk})
    if not channel.active:
        raise DomainError("channel_inactive", f"Channel {channel.code} is not active", {"channel": channel.pk})
    if ChannelListing.objects.filter(product=product, channel=channel).exists():
        raise _duplicate_listing(product, channel)
    try:
        with transaction.atomic():
            return _create(actor, ChannelListing, "sales_channellisting", product=product, channel=channel, **data)
    except IntegrityError:  # created by a concurrent request after our check
        raise _duplicate_listing(product, channel)


@transaction.atomic
def update_listing(*, actor, listing_id, **changes) -> ChannelListing:
    """Price and external id edits; the audit row keeps the old and new price."""
    return _update(actor, ChannelListing, "sales_channellisting", listing_id, **changes)


@transaction.atomic
def create_customer(*, actor, **data) -> Customer:
    return _create(actor, Customer, "sales_customer", **data)


@transaction.atomic
def update_customer(*, actor, customer_id, **changes) -> Customer:
    """An order keeps the details it was placed with, and the customer row is its ship-to (docs/05): once a customer
    has orders, only `active` may change; new contact details or a new address are a new customer (#352)."""
    customer = Customer.objects.select_for_update().get(pk=customer_id)
    changed = sorted(f for f, v in changes.items() if f != "active" and getattr(customer, f) != v)
    if changed and customer.orders.exists():
        raise DomainError(
            "customer_has_orders",
            "This customer already has orders, which keep these details. Add a new customer for new details.",
            {f: "locked" for f in changed},
        )
    return _update(actor, Customer, "sales_customer", customer_id, **changes)


def next_order_no(skip: int = 0) -> str:
    """MST-<n>: one more than the highest numeric order number so far, starting at 10001.

    `skip` moves further on when the next number is already taken as a WhatsApp ref.
    """
    highest = (
        SalesOrder.objects.filter(order_no__regex=r"^MST-[0-9]+$")
        .annotate(n=Cast(Substr("order_no", len(ORDER_PREFIX) + 1), IntegerField()))
        .aggregate(m=Max("n"))["m"]
    )
    return f"{ORDER_PREFIX}{max(highest or 0, FIRST_ORDER_NO - 1) + 1 + skip}"


def _check_order_inputs(channel, customer, items):
    if not channel.active:
        raise DomainError("channel_inactive", f"Channel {channel.code} is not active")
    if not customer.active:
        raise DomainError("customer_inactive", "This customer is not active")
    for item in items:
        product = item["product"]
        if not product.active or product.deleted_at is not None:
            raise DomainError("product_inactive", f"Product {product.sku} is not active", {"product": product.pk})


def _priced_items(channel, items):
    """Snapshot unit_price (given, else the channel listing price, else base price) and gst_rate."""
    listing_prices = dict(
        ChannelListing.objects.filter(channel=channel, product__in=[i["product"] for i in items])
        .values_list("product_id", "price")
    )
    priced = []
    for item in items:
        product = item["product"]
        unit_price = item.get("unit_price")
        if unit_price is None:
            unit_price = listing_prices.get(product.pk, product.base_price)
        priced.append(
            {
                "product": product,
                "qty": item["qty"],
                "unit_price": money(unit_price),
                "gst_rate": Decimal(item.get("gst_rate") or 0),
                "store_quote": item.get("store_quote"),  # set only by the website checkout
                "honeycomb_quote": item.get("honeycomb_quote"),
            }
        )
    return priced


@transaction.atomic
def create_order(
    *, actor, channel, customer, items, channel_order_ref="", shipping_fee=0,
    payment_status=SalesOrder.Payment.PENDING, placed_at=None,
) -> SalesOrder:
    """Record an order entered by hand (or imported). Prices are GST-exclusive."""
    _check_order_inputs(channel, customer, items)
    channel_order_ref = (channel_order_ref or "").strip()
    if not channel_order_ref and channel.kind != Channel.Kind.WHATSAPP:
        raise DomainError(
            "channel_order_ref_required", "The marketplace order id is required for this channel",
            {"channel_order_ref": ["This field is required."]}, status_code=400,
        )
    if channel_order_ref and SalesOrder.objects.filter(channel=channel, channel_order_ref=channel_order_ref).exists():
        raise DomainError(
            "duplicate_order", f"Order {channel_order_ref} from {channel.code} is already recorded",
            {"channel_order_ref": channel_order_ref},
        )

    priced = _priced_items(channel, items)
    subtotal = sum((i["unit_price"] * i["qty"] for i in priced), Decimal("0"))
    gst_amount = sum((money(i["unit_price"] * i["qty"] * i["gst_rate"] / 100) for i in priced), Decimal("0"))
    shipping_fee = money(shipping_fee)
    if subtotal + shipping_fee + gst_amount > MAX_AMOUNT:
        raise DomainError("amount_too_large", "The order total is too large", status_code=400)

    order = None
    skip = 0
    for _ in range(ORDER_NO_RETRIES):
        order_no = next_order_no(skip)
        try:
            with transaction.atomic():  # savepoint: a clash rolls back only this attempt
                order = SalesOrder.objects.create(
                    order_no=order_no,
                    channel=channel,
                    channel_order_ref=channel_order_ref or order_no,
                    customer=customer,
                    subtotal=money(subtotal),
                    shipping_fee=shipping_fee,
                    gst_amount=money(gst_amount),
                    total=money(subtotal + shipping_fee + gst_amount),
                    payment_status=payment_status,
                    placed_at=placed_at or timezone.now(),
                )
            break
        except IntegrityError:
            if channel_order_ref:
                if SalesOrder.objects.filter(channel=channel, channel_order_ref=channel_order_ref).exists():
                    raise DomainError(
                        "duplicate_order", f"Order {channel_order_ref} from {channel.code} is already recorded",
                        {"channel_order_ref": channel_order_ref},
                    )
            elif SalesOrder.objects.filter(channel=channel, channel_order_ref=order_no).exists():
                skip += 1  # this number is already used as a hand-typed WhatsApp ref; move past it
            continue  # otherwise someone took this order number meanwhile; read the highest again
    if order is None:
        raise DomainError("order_no_unavailable", "Could not issue an order number, please retry")

    OrderItem.objects.bulk_create(
        [OrderItem(order=order, product=i["product"], qty=i["qty"], unit_price=i["unit_price"],
                   gst_rate=i["gst_rate"], store_quote=i["store_quote"], honeycomb_quote=i["honeycomb_quote"])
         for i in priced]
    )
    audit.log(
        actor, "create", "sales_salesorder", order.pk,
        after={"order_no": order.order_no, "channel": channel.code, "total": str(order.total), "items": len(priced)},
    )
    return order


# ---- order status actions ---------------------------------------------------------------

CANCELLABLE = (
    SalesOrder.Status.NEW, SalesOrder.Status.CONFIRMED, SalesOrder.Status.IN_PRODUCTION, SalesOrder.Status.READY,
)


def _units_started():
    """Lithophane unit statuses past the point of no return (imported late: fulfilment imports sales)."""
    from apps.fulfilment.models import LithophaneUnit

    U = LithophaneUnit.Status
    return (U.PRINTING, U.QC_DONE, U.REJECTED)


def _lock_order(order_id) -> SalesOrder:
    return SalesOrder.objects.select_for_update().get(pk=order_id)


def _expect_status(order, *allowed):
    if order.status not in allowed:
        raise DomainError(
            "wrong_status", f"Order is {order.status}; this needs {' or '.join(allowed)}", {"status": order.status}
        )


def _set_status(actor, order, status):
    before = order.status
    order.status = status
    order.save(update_fields=["status", "updated_at"])
    audit.log(actor, "update", "sales_salesorder", order.pk, {"status": before}, {"status": status})


def _batch_items(order):
    return [i for i in order.items.select_related("product") if i.product.tracking_level == Product.Tracking.BATCH]


def lock_order_lots(order) -> list[int]:
    """Lock the lots behind the order's active reservations in id order (as confirm does) so that
    confirm, cancel and ship never lock the same lots in different orders and deadlock."""
    # ids first, then lock exactly those rows: PostgreSQL refuses FOR UPDATE with DISTINCT
    lot_ids = set(StockReservation.objects.filter(order_item__order=order, status=StockReservation.Status.ACTIVE)
                  .values_list("lot_id", flat=True))
    return list(StockLot.objects.select_for_update().filter(pk__in=lot_ids).order_by("id").values_list("id", flat=True))


def _item_done(item) -> bool:
    """Batch item: fully reserved. Unit item: every unit done (lithophane: passed QC; honeycomb: printed)."""
    if item.product.tracking_level == Product.Tracking.BATCH:
        reserved = sum(item.reservations.filter(status=StockReservation.Status.ACTIVE).values_list("qty", flat=True))
        return reserved >= item.qty
    if item.product.category == Product.Category.HONEYCOMB:
        return item.honeycomb_units.filter(status="done").count() >= item.qty
    from apps.fulfilment.models import LithophaneUnit

    return item.lithophane_units.filter(status=LithophaneUnit.Status.QC_DONE).count() >= item.qty


def refresh_order_status(order, actor=None) -> SalesOrder:
    """confirmed / in_production -> ready when every batch item is reserved and every unit is qc_done.
    While a unit item is not done the order is in_production (docs/05, "ready" and "in_production" rules)."""
    if order.status not in (SalesOrder.Status.CONFIRMED, SalesOrder.Status.IN_PRODUCTION):
        return order
    items = list(order.items.select_related("product"))
    if all(_item_done(i) for i in items):
        _set_status(actor, order, SalesOrder.Status.READY)
    elif order.status == SalesOrder.Status.CONFIRMED and any(
        i.product.tracking_level != Product.Tracking.BATCH and not _item_done(i) for i in items
    ):
        _set_status(actor, order, SalesOrder.Status.IN_PRODUCTION)
    return order


@transaction.atomic
def confirm_order(*, actor, order_id) -> SalesOrder:
    """new -> confirmed: reserve every batch-tracked item, oldest lot first (all or nothing), and
    create one lithophane unit per qty for made-to-order items. An item already holding stock (a store cart reserves
    at checkout, #339) reserves only the rest."""
    order = _lock_order(order_id)
    _expect_status(order, SalesOrder.Status.NEW)
    # what the order's items already hold (their rows change only under the order's lock, held now)
    held = dict(StockReservation.objects.filter(order_item__order=order, status=StockReservation.Status.ACTIVE)
                .values("order_item_id").annotate(n=Sum("qty")).values_list("order_item_id", "n"))
    items = [i for i in _batch_items(order) if i.qty > held.get(i.pk, 0)]

    # Lock every lot involved (in id order, so two confirms cannot deadlock), then check all items first.
    product_ids = sorted({i.product_id for i in items})
    lots = list(StockLot.objects.select_for_update().filter(product_id__in=product_ids).order_by("id"))
    available = {pid: 0 for pid in product_ids}
    for lot in lots:
        available[lot.product_id] += lot.available
    shortfalls = []
    for item in items:
        have, need = available[item.product_id], item.qty - held.get(item.pk, 0)
        if have < need:
            shortfalls.append(
                {"order_item_id": item.pk, "product_id": item.product_id, "sku": item.product.sku,
                 "requested": need, "available": max(have, 0), "shortfall": need - max(have, 0)}
            )
        available[item.product_id] = have - need
    if shortfalls:
        total = sum(s["shortfall"] for s in shortfalls)
        raise DomainError(
            "insufficient_stock", f"Not enough stock for {len(shortfalls)} item(s), {total} unit(s) short",
            {"items": shortfalls},
        )

    for item in items:
        inventory.reserve(actor=actor, order_item=item, qty=item.qty - held.get(item.pk, 0))
    from apps.fulfilment.services import create_lithophane_units  # fulfilment imports sales, so import late
    from apps.honeycomb.services import create_units as create_honeycomb_units

    for item in order.items.select_related("product"):
        if item.product.tracking_level == Product.Tracking.BATCH:
            continue
        # made to order: no stock is reserved
        if item.product.category == Product.Category.HONEYCOMB:
            create_honeycomb_units(actor=actor, order_item=item)
        else:
            create_lithophane_units(actor=actor, order_item=item)
    _set_status(actor, order, SalesOrder.Status.CONFIRMED)
    from apps.production.services import auto_plan_item

    for item in order.items.select_related("product"):
        auto_plan_item(item)  # print batches for the units, unless batches are planned by hand
    return refresh_order_status(order, actor)


@transaction.atomic
def cancel_order(*, actor, order_id) -> SalesOrder:
    """Cancel before shipping and give back every reservation."""
    order = _lock_order(order_id)
    _expect_status(order, *CANCELLABLE)
    from apps.fulfilment.models import LithophaneUnit
    from apps.production.services import release_order_units

    release_order_units(actor=actor, order=order)  # off the plates that printed nothing yet (#373)

    on_plate = Q(batch__status__in=("planned", "in_progress"))  # already on a print plate
    # lock only the unit rows (PostgreSQL refuses FOR UPDATE with COUNT or on the nullable side of a join)
    started = len(
        LithophaneUnit.objects.select_for_update(of=("self",))
        .filter(Q(status__in=_units_started()) | on_plate, order_item__order=order)
        .values_list("pk", flat=True)
    )
    if started:
        raise DomainError(
            "units_in_production",
            "A custom unit of this order is on a print plate or already printed; cancel that batch first",
            {"units": started},
        )
    from apps.honeycomb.models import HoneycombUnit

    HU = HoneycombUnit.Status
    honeycomb = list(HoneycombUnit.objects.select_for_update(of=("self",)).filter(order_item__order=order).exclude(
        status=HU.CANCELLED))
    planned = set(HoneycombUnit.objects.filter(order_item__order=order).filter(on_plate).values_list("pk", flat=True))
    printing = [u.unit_code for u in honeycomb if u.status in (HU.PRINTING, HU.DONE) or u.pk in planned]
    if printing:
        raise DomainError("units_in_production", "A honeycomb piece of this order is on a print plate, printing or printed; "
                          "cancel that batch first",
                          {"units": len(printing)})
    for unit in honeycomb:
        before = unit.status
        unit.status = HU.CANCELLED
        unit.save(update_fields=["status", "updated_at"])
        audit.log(actor, "update", "honeycomb_honeycombunit", unit.pk, {"status": before},
                  {"status": "cancelled", "reason": "order cancelled"})
    lock_order_lots(order)
    for item in order.items.all():
        inventory.release(actor=actor, order_item=item)
    _set_status(actor, order, SalesOrder.Status.CANCELLED)
    return order


# ---- price suggestion (docs/05, "Cost snapshot and suggested price") -------------------------


def latest_cost_batch(product):
    from apps.production.models import PrintBatch

    return (
        PrintBatch.objects.filter(product=product, status=PrintBatch.Status.CLOSED, qty_good__gt=0)
        .order_by("-ended_at", "-id")
        .first()
    )


def round_to_ending(value: Decimal, ending: int) -> Decimal:
    """Round up to the next whole number whose last digit is `ending` (e.g. 137.20 -> 139)."""
    whole = int(value.to_integral_value(rounding="ROUND_CEILING"))
    return Decimal(whole + (ending - whole % 10) % 10)


def _setting(key) -> Decimal:
    """A numeric setting, or 409 invalid_setting instead of a 500 when the stored value is bad."""
    from decimal import InvalidOperation

    try:
        value = get_decimal(key)
    except (InvalidOperation, ValueError):
        value = None
    if value is None or not value.is_finite() or value < 0:
        raise DomainError("invalid_setting", f"Setting {key} is not a valid non-negative number", {"key": key})
    return value


def suggest_price(product, channel) -> dict:
    """Every step of the suggested price as Decimals; the named steps add up to `suggested_price`."""
    from apps.production.services import cost_per_good_unit

    batch = latest_cost_batch(product)
    if batch is None:
        raise DomainError(
            "no_cost_data", f"{product.sku} has no QC'd batch with good units yet", {"product": product.pk}
        )
    steps = {"cost_per_good_unit": cost_per_good_unit(batch), **_unit_extras()}
    return {"batch_no": batch.batch_no, **_price_tail(steps, channel)}


def price_from_estimate(*, grams, minutes, printer, cost_per_kg, channel, frame_print=Decimal(0),
                        components=Decimal(0), started_at=None) -> dict:
    """The price of a made-to-order print from the slicer's (or the estimate's) grams and minutes,
    costed like a run (filament, electricity by the tariff, printer wear), plus what goes with every piece (its
    bill of materials: `frame_print` for the printed parts, `components` for the bought ones; #320), and then
    priced like `suggest_price`, with the own store's GST included (docs/05 "Price from an estimate").
    Every step as Decimals; the named steps add up to `suggested_price`."""
    frame_print, components = _amount("frame_print", frame_print), _amount("components", components)
    steps = {
        **_print_steps(grams=grams, minutes=minutes, printer=printer, cost_per_kg=cost_per_kg, started_at=started_at),
        "frame_print": money(frame_print),
        "components": money(components),
        **_unit_extras(),
    }
    return _price_tail(steps, channel, store_gst_rate=_setting("store_gst_pct") / 100)


def _print_steps(*, grams, minutes, printer, cost_per_kg, started_at=None) -> dict:
    """What one print costs to run: filament, electricity by the tariff in force, printer wear."""
    from apps.core import tariff
    from apps.production.services import time_costs

    grams, minutes = _amount("grams", grams), _amount("minutes", minutes)
    cost_per_kg = _amount("cost_per_kg", cost_per_kg)
    start = started_at or timezone.now()
    in_force = tariff.tariff_at(start)
    if in_force is None:
        raise DomainError("no_tariff", "No electricity tariff is in force; add one in Settings")
    end = start + datetime.timedelta(microseconds=int(minutes * 60_000_000))
    electricity, printer_wear = time_costs(start, end, printer.avg_watts, tariff.tariff_snapshot(in_force),
                                           printer.wear_rate_per_hour())
    return {"filament": money(grams / 1000 * cost_per_kg), "electricity": electricity, "printer_wear": printer_wear}


def store_pricing_printer():
    """The active printer set in `store_pricing_printer`; 409 store_not_configured without one."""
    from apps.catalog.models import Printer

    printer_id = _setting("store_pricing_printer")
    printer = (Printer.objects.filter(pk=int(printer_id), active=True).first()
               if printer_id == printer_id.to_integral_value() and printer_id > 0 else None)
    if printer is None:
        raise DomainError("store_not_configured", "Choose the printer that prices store quotes in Settings",
                          {"key": "store_pricing_printer"})
    return printer


def print_cost(*, grams, minutes, cost_per_kg=None, started_at=None) -> dict:
    """What a printed part costs to make now (docs/05 "bom_line"; #319): the print steps of `price_from_estimate`
    on the store pricing printer, without the price tail. Filament at `cost_per_kg`, or `lithophane_cost_per_kg`
    when None. {filament, electricity, printer_wear, total} as Decimals."""
    steps = _print_steps(grams=grams, minutes=minutes, printer=store_pricing_printer(),
                         cost_per_kg=_setting("lithophane_cost_per_kg") if cost_per_kg is None else cost_per_kg,
                         started_at=started_at)
    return {**steps, "total": sum(steps.values(), Decimal("0.00"))}


def quote_price(*, grams, minutes, parts=None, part_costs=None) -> dict:
    """The price of a store quote (a made-to-order lithophane or honeycomb piece) priced now, on the active Website
    channel and the printer set in `store_pricing_printer`, with filament at `lithophane_cost_per_kg`. `parts` is
    the lithophane size or honeycomb frame whose bill of materials goes into every piece (#320): its printed
    parts as `frame_print`, its bought parts as `components`, read fresh (`bom.costs`); or `part_costs`, those two
    already worked out (re-pricing many rows of one size). 409 store_not_configured when the printer or the
    channel is missing."""
    from apps.catalog import bom

    printer = store_pricing_printer()
    channel = Channel.objects.filter(code="website", active=True).first()
    if channel is None:
        raise DomainError("store_not_configured", "The Website channel is missing or inactive", {"channel": "website"})
    now = timezone.now()
    if part_costs is None:
        part_costs = bom.costs(parts, now) if parts is not None else {}
    return price_from_estimate(grams=grams, minutes=minutes, printer=printer,
                               cost_per_kg=_setting("lithophane_cost_per_kg"), channel=channel,
                               frame_print=part_costs.get("frame_print", Decimal(0)),
                               components=part_costs.get("components", Decimal(0)), started_at=now)


def steps_snapshot(steps: dict) -> dict:
    """A price's steps as saved with what was priced (#334): money as strings, so the order page can show the
    Owner the breakdown it was sold at, whatever the settings say later."""
    return {k: str(v) for k, v in steps.items()}


def _amount(name, value) -> Decimal:
    """A finite, non-negative number (via str, so a float such as 0.1 is not taken at binary precision)."""
    from decimal import InvalidOperation

    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        number = None
    if isinstance(value, bool) or number is None or not number.is_finite() or number < 0 or number.adjusted() > 9:
        raise DomainError("validation_error", "Some inputs are not valid",
                          {name: ["A finite number, 0 or more, is required."]}, status_code=400)
    return number


def _unit_extras() -> dict:
    return {
        "wear": money(_setting("wear_per_unit")),
        "packing": money(_setting("packing_cost")),
        "own_time": money(_setting("own_time_per_unit")),
    }


def _price_tail(steps: dict, channel, store_gst_rate=None) -> dict:
    """From the unit cost steps to the price: shipping, profit, the channel's fee (and GST on it),
    the store's GST when given, rounded up to the price ending. The steps add up to the price."""
    commission_rate = Decimal(channel.commission_pct) / 100
    gst_rate = _setting("gst_on_fees_pct") / 100
    fee_rate = commission_rate * (1 + gst_rate)
    keep_rate = 1 / (1 + store_gst_rate) if store_gst_rate is not None else Decimal(1)  # share not owed as GST
    if fee_rate >= keep_rate:
        raise DomainError("fees_too_high", "Commission plus GST on it take the whole price", {"channel": channel.pk})
    ending = _setting("price_ending")
    if ending != ending.to_integral_value() or ending > 9:
        raise DomainError("invalid_setting", "Setting price_ending must be one digit, 0 to 9", {"key": "price_ending"})
    ending = int(ending)

    full_unit_cost = sum(steps.values(), Decimal("0"))
    shipping = money(_setting("shipping_cost_per_unit"))
    cost_to_cover = full_unit_cost + shipping
    # the percentage of the cost, but never less than the minimum profit per unit (0 turns the floor off)
    profit = max(money(cost_to_cover * _setting("profit_pct") / 100), money(_setting("min_profit_per_unit")))
    raw_price = (cost_to_cover + profit) / (keep_rate - fee_rate)  # fees are a share of the selling price
    suggested = round_to_ending(raw_price, ending)
    # The channel charges its commission on the price the product actually sells at.
    commission = money(suggested * commission_rate)
    gst_on_commission = money(commission * gst_rate)
    parts = full_unit_cost + shipping + profit + commission + gst_on_commission
    result = {**steps, "full_unit_cost": full_unit_cost, "shipping": shipping, "profit": profit,
              "commission": commission, "gst_on_commission": gst_on_commission}
    if store_gst_rate is not None:
        result["store_gst"] = money(suggested - suggested * keep_rate)
        parts += result["store_gst"]
    result["rounding"] = suggested - parts
    result["suggested_price"] = money(suggested)
    return result


# ---- marketplace stock figures (docs/06 "Outbound") ------------------------------------


def stock_buffer() -> int:
    value = _setting("channel_stock_buffer")
    if value != value.to_integral_value():
        raise DomainError("invalid_setting", "Setting channel_stock_buffer must be a whole number",
                          {"key": "channel_stock_buffer"})
    return int(value)


def qty_to_push(listing, available=None, buffer=None):
    """The stock figure to show on the marketplace: available minus a small buffer, never below 0.
    None for made-to-order products, which have no stock figure."""
    if listing.product.tracking_level != Product.Tracking.BATCH:
        return None
    if available is None:
        available = inventory.available_for(listing.product)
    return max(0, available - (stock_buffer() if buffer is None else buffer))


def needs_push(listing, to_push) -> bool:
    """A figure is due when it differs from what was last entered, for active products on active channels."""
    return (to_push is not None and to_push != listing.qty_pushed
            and listing.product.active and listing.product.deleted_at is None and listing.channel.active)


@transaction.atomic
def mark_pushed(*, actor, listing_id, qty) -> ChannelListing:
    """The Owner updated the figure on Amazon or Flipkart by hand: record exactly what they entered and when."""
    stock_buffer()  # a bad setting is refused before anything is written
    listing = ChannelListing.objects.select_for_update().select_related("product", "channel").get(pk=listing_id)
    if listing.product.tracking_level != Product.Tracking.BATCH:
        raise DomainError("no_stock_figure", f"{listing.product.sku} is made to order; it has no stock figure")
    before = {"qty_pushed": listing.qty_pushed,
              "last_synced_at": listing.last_synced_at.isoformat() if listing.last_synced_at else None}
    listing.qty_pushed = qty
    listing.last_synced_at = timezone.now()
    listing.save(update_fields=["qty_pushed", "last_synced_at", "updated_at"])
    audit.log(actor, "update", "sales_channellisting", listing.pk, before,
              {"qty_pushed": qty, "last_synced_at": listing.last_synced_at.isoformat()})
    return listing


# ---- online payments (docs/06 "POST /hooks/razorpay/") ---------------------------------------------------------

PAID_EVENTS = ("payment.captured", "order.paid")


def _paid_at(payment: dict, payload: dict):
    """When the customer paid: the payment's created_at (Razorpay has no capture time on the entity), else
    the event's, else now. Never the time a nightly retry happened to run, when Razorpay gave one."""
    for value in (payment.get("created_at"), payload.get("created_at")):
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            return datetime.datetime.fromtimestamp(value, tz=datetime.UTC)
    return timezone.now()


def _keep_quote_photo(order) -> str:
    """A cancelled website order was paid after all: take its quote back from the purge (it was let go when the
    order was cancelled), so the Owner can still remake the order. Says where the photo stands, for the alert."""
    from apps.fulfilment.models import LithophaneUnit
    from apps.store.models import LithophaneQuote

    from apps.honeycomb.models import HoneycombUnit

    held = list(LithophaneUnit.objects.filter(order_item__order=order, photo_deleted_at__isnull=True)
                .exclude(photo_key="").values_list("unit_code", flat=True))
    held += list(HoneycombUnit.objects.filter(order_item__order=order, photo_deleted_at__isnull=True)
                 .exclude(photo_key="").values_list("unit_code", flat=True))
    if held:  # units were made (a hand confirm): their photos follow the cancelled order's retention
        return (f"its photo is held by {', '.join(held)} and is deleted at the next photo purge, as for any "
                "cancelled order; download it now if you will remake the order")
    kept = True
    # ids first: PostgreSQL refuses FOR UPDATE together with DISTINCT
    ids = set(OrderItem.objects.filter(order=order, store_quote__isnull=False).values_list("store_quote_id", flat=True))
    for quote in LithophaneQuote.objects.select_for_update().filter(pk__in=ids).order_by("pk"):
        if not quote.photo_key:
            kept = False
            continue
        if quote.status != LithophaneQuote.Status.ORDERED:
            before = quote.status
            quote.status = LithophaneQuote.Status.ORDERED
            quote.save(update_fields=["status", "updated_at"])
            audit.log(None, "update", "store_lithophanequote", quote.pk, {"status": before},
                      {"status": quote.status, "reason": "order paid after cancel"})
    from apps.honeycomb.models import HoneycombQuote

    ids = set(OrderItem.objects.filter(order=order, honeycomb_quote__isnull=False)
              .values_list("honeycomb_quote_id", flat=True))
    for quote in HoneycombQuote.objects.select_for_update().filter(pk__in=ids).order_by("pk"):
        if not quote.photo_key:
            kept = False
            continue
        if quote.status != HoneycombQuote.Status.ORDERED:
            before = quote.status
            quote.status = HoneycombQuote.Status.ORDERED
            quote.save(update_fields=["status", "updated_at"])
            audit.log(None, "update", "honeycomb_honeycombquote", quote.pk, {"status": before},
                      {"status": quote.status, "reason": "order paid after cancel"})
    return "its photo is kept until you decide" if kept else "its photo was already deleted"


WEBSITE_CHANNEL = "website"  # the own store's channel code (also apps.store.services.WEBSITE)


def _queue_confirmation(order_pk) -> None:
    """After the payment commits. Nothing here may fail the webhook or the nightly retry loop: a broker that is
    down, or a send failing inline without one, only tells the Owner."""
    from apps.store.tasks import send_order_confirmation  # store imports sales: import late

    try:
        send_order_confirmation.delay(order_pk)
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("apps.core.alerts").error(
            "Owner alert: the confirmation email of order id %s could not be queued (%s); tell the customer",
            order_pk, type(exc).__name__)


@transaction.atomic
def apply_payment_event(payload: dict) -> str:
    """Apply a verified Razorpay event. A captured payment marks its order paid and confirms it; anything
    surprising (a wrong amount, a payment for a cancelled or refunded order, a second payment, a confirm that
    fails) keeps what we know and tells the Owner once, because a paid order must never look unpaid. Events
    that are not ours (Payment Links, QR codes: no or an unknown order id) are ignored. Safe to run again."""
    alerts = logging.getLogger("apps.core.alerts")
    name = payload.get("event")
    if name not in PAID_EVENTS:
        return "ignored"  # payment.failed and the rest are only stored
    payment = (((payload.get("payload") or {}).get("payment") or {}).get("entity")) or {}
    payment_id, ref = str(payment.get("id") or ""), str(payment.get("order_id") or "")
    order = SalesOrder.objects.select_for_update().filter(payment_ref=ref).first() if ref else None
    if order is None or not payment_id:
        # every payment on the account is sent; ours always have an order opened before Checkout
        logging.getLogger(__name__).info("Razorpay %s %s (order %r) is not a store order; ignored",
                                         name, payment_id, ref)
        return "not_ours"
    expected = int(order.total * 100)
    if payment.get("amount") != expected or str(payment.get("currency") or "INR") != "INR":
        alerts.error("Owner alert: payment %s for order %s is %s %s, the order is %s paise; it was not applied. "
                     "Check it in Razorpay and refund it or settle the order by hand",
                     payment_id, order.order_no, payment.get("amount"), payment.get("currency"), expected)
        return "amount_mismatch"  # applied: a wrong amount never becomes right, so no nightly retries

    if order.payment_status != SalesOrder.Payment.PENDING:  # paid, refunded or COD: settled already
        if order.payment_id and order.payment_id != payment_id:
            alerts.error("Owner alert: order %s (%s) got another payment %s besides %s; refund one in Razorpay",
                         order.order_no, order.payment_status, payment_id, order.payment_id)
            return "second_payment"
        return "already_settled"  # payment.captured and order.paid both come for one payment

    _mark_paid(None, order, method=SalesOrder.Method.RAZORPAY, payment_id=payment_id,
               paid_at=_paid_at(payment, payload))
    if order.status == SalesOrder.Status.CANCELLED:
        photo = _keep_quote_photo(order)
        alerts.error("Owner alert: order %s was paid (%s) after it was cancelled; refund it in Razorpay or "
                     "remake the order (%s)", order.order_no, payment_id, photo)
        return "paid_after_cancel"
    return _after_payment(order)


def _mark_paid(actor, order, *, method, payment_id, paid_at) -> None:
    before = {"payment_status": order.payment_status, "payment_id": order.payment_id,
              "payment_method": order.payment_method}
    order.payment_status = SalesOrder.Payment.PAID
    order.payment_id, order.payment_method, order.paid_at = payment_id, method, paid_at
    order.save(update_fields=["payment_status", "payment_id", "payment_method", "paid_at", "updated_at"])
    audit.log(actor, "update", "sales_salesorder", order.pk, before,
              {"payment_status": order.payment_status, "payment_id": payment_id, "payment_method": method})


def _after_payment(order, actor=None) -> str:
    """What follows a payment of an order that is not cancelled, online or recorded by staff: the website
    confirmation email after commit, then confirm_order (units for made-to-order items) in a savepoint, so a
    failed confirm keeps the payment on record and tells the Owner."""
    if order.channel.code == WEBSITE_CHANNEL:
        transaction.on_commit(lambda pk=order.pk: _queue_confirmation(pk))
    if order.status != SalesOrder.Status.NEW:
        return "paid"
    try:
        with transaction.atomic():
            confirm_order(actor=actor, order_id=order.pk)
    except Exception:  # noqa: BLE001 - whatever went wrong, the payment stays on record
        logging.getLogger("apps.core.alerts").exception(
            "Owner alert: order %s is paid but could not be confirmed; confirm it by hand", order.order_no)
        return "paid_not_confirmed"
    return "confirmed"


MANUAL_METHODS = ("upi", "bank", "cash", "other")
MAX_REFERENCE = 57  # payment_id holds 64: "manual:" + the reference, never cut
# a payment taken a little before the order was entered by hand is normal; years before is a typo
PAID_BEFORE_PLACED = datetime.timedelta(days=30)


@transaction.atomic
def record_manual_payment(*, actor, order_id, method, reference="", paid_at=None) -> tuple[SalesOrder, str]:
    """Staff collected the money outside the app (WhatsApp/Instagram, UPI, bank, cash): mark the order paid
    and continue exactly as after an online payment (confirm, units, confirmation email). Returns the order and
    what happened ("confirmed", "paid" when it was already confirmed, "paid_not_confirmed")."""
    order = _lock_order(order_id)
    errors = {}
    if method not in MANUAL_METHODS:
        errors["method"] = [f"Must be one of: {', '.join(MANUAL_METHODS)}."]
    reference = (reference or "").strip()
    if method != "cash" and not reference:
        errors["reference"] = ["Enter the UPI or bank reference (or what identifies the payment)."]
    if len(reference) > MAX_REFERENCE:
        errors["reference"] = [f"At most {MAX_REFERENCE} characters."]
    paid_at = paid_at or timezone.now()
    if paid_at > timezone.now() + datetime.timedelta(minutes=5):
        errors["paid_at"] = ["The payment date cannot be in the future."]
    elif paid_at < order.placed_at - PAID_BEFORE_PLACED:
        errors["paid_at"] = ["The payment date is long before the order was placed; check the year."]
    if errors:
        raise DomainError("validation_error", "The payment details are not valid", errors, status_code=400)
    if order.status == SalesOrder.Status.CANCELLED:
        raise DomainError("order_cancelled", "This order is cancelled; remake it instead", {"status": order.status})
    if order.payment_status != SalesOrder.Payment.PENDING:
        raise DomainError("not_pending", f"This order is already {order.payment_status}",
                          {"payment_status": order.payment_status})
    if order.payment_ref:
        raise DomainError("paid_online", "This order is paid online through Razorpay; its payment is recorded "
                          "when Razorpay reports it", {"payment_ref": order.payment_ref})
    _mark_paid(actor, order, method=method, payment_id=f"manual:{reference or method}", paid_at=paid_at)
    return order, _after_payment(order, actor)
