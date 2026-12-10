"""A signed-in customer's cart and wishlist (docs/04 "Cart", docs/06 "/store/cart/"; #339).

A cart line is a listed stocked product × qty (or a ready-made design's stock product at the design's price, #361),
or a priced quote (a lithophane, a honeycomb, a ready-made design's).
Every read prices and checks each line again: a product off sale or short of stock, a quote expired or ordered, a
price changed since it was added. Checkout makes one order with an item per line, in one transaction: the quotes
are locked and checked with the single-quote order's rules, the stocked lines reserved (all or nothing), the quotes
marked ordered and the cart emptied. Payment then works as for one quote."""
import logging
import secrets
from decimal import Decimal

from django.db import transaction
from rest_framework.exceptions import NotFound

from apps.core.exceptions import DomainError

from .models import StoreAccount, StoreCartLine, StoreWishlistItem

log = logging.getLogger(__name__)

MAX_QTY = 20
MAX_LINES = 30


def _invalid(fields: dict) -> DomainError:
    return DomainError("validation_error", "Some inputs are not valid", fields, status_code=400)


# ---- finding what a line is ------------------------------------------------------------------------------------

def _listed_product(sku):
    from apps.catalog.shop import listed_products

    return listed_products().filter(sku=sku).first()


def _find_quote(token, *, lock=False):
    """The customer quote with this token, lithophane or honeycomb (never a staff test), or None."""
    from apps.honeycomb.models import HoneycombQuote

    from .models import LithophaneQuote

    for model in (HoneycombQuote, LithophaneQuote):
        qs = model.objects.select_for_update() if lock else model.objects
        quote = qs.filter(token=token, is_test=False).first()
        if quote is not None:
            return quote
    return None


def _quote_name(quote) -> str:
    from apps.honeycomb.models import HoneycombQuote

    if isinstance(quote, HoneycombQuote):
        product = quote.frame.product.name if quote.frame_id else "Honeycomb portrait"
        design = quote.sold_design.name if quote.sold_design_id else ""
        return f"{design}, {product}" if design else product
    size = quote.size.name if quote.size_id else ""
    return f"{quote.design.name}, {size}" if quote.design_id else f"Lithophane {size}".strip()


def _quote_detail(quote) -> str:
    from apps.honeycomb.models import HoneycombQuote

    if isinstance(quote, HoneycombQuote) and quote.frame_id:
        return f"{quote.frame.name} frame"
    return ""


def _quote_image(quote) -> str | None:
    from apps.core import storage
    from apps.honeycomb.models import HoneycombQuote

    key = quote.client_preview_key if isinstance(quote, HoneycombQuote) else quote.preview_key
    return storage.download_url(key) if key else None


def _from_photo(quote) -> bool:
    """Made from the customer's own photo (not a ready-made design)."""
    from apps.honeycomb.models import HoneycombQuote

    return not (quote.sold_design_id if isinstance(quote, HoneycombQuote) else quote.design_id)


def _quote_problem(quote) -> str | None:
    from .services import check_orderable

    try:
        check_orderable(quote)
    except DomainError as exc:
        return exc.message
    return None


# ---- the cart --------------------------------------------------------------------------------------------------

def read_cart(account: StoreAccount) -> dict:
    """Every line priced and checked now: {lines, total, can_checkout, photo}. Reading changes nothing: a price
    changed since the line was added is flagged (with the old one) until the line is ordered or removed. `total` is
    exactly what the order charges; `photo` when a line is made from the customer's own photo (the consent)."""
    from apps.core.services import get_decimal

    gst_pct = get_decimal("store_gst_pct")
    from apps.catalog.shop import photos_of
    from apps.core import storage
    from apps.inventory.services import available_by_product

    lines = list(StoreCartLine.objects.filter(account=account).select_related("product"))
    stock = available_by_product([ln.product_id for ln in lines if ln.product_id])
    listed = set()
    if stock:
        from apps.catalog.shop import listed_products

        listed = set(listed_products().filter(pk__in=list(stock)).values_list("pk", flat=True))
    from . import design_stock

    out, total, ok, photo = [], Decimal("0"), bool(lines), False
    for line in lines:
        if line.product_id:
            p = line.product
            design = design_stock.offer(p) if p.pk not in listed else None
            price = design["price"] if design else p.store_price
            available = stock.get(p.pk, 0)
            problem = None
            if p.pk not in listed and design is None:
                problem = "No longer on sale."
            elif available <= 0:
                problem = "Out of stock."
            elif available < line.qty:
                problem = f"Only {available} left."
            photos = photos_of(p) if p.pk in listed else []
            image = design["image_key"] if design else (photos[0].key if photos else None)
            row = {"id": line.pk, "kind": "product", "sku": p.sku, "name": p.name, "detail": "",
                   "image_url": storage.download_url(image) if image else None, "qty": line.qty,
                   "available": max(available, 0), "link": design_stock.link(p, design)}
        else:
            quote = _find_quote(line.quote_token)
            if quote is None:
                price, problem = None, "This quote is gone; start a new one."
                row = {"id": line.pk, "kind": "quote", "quote": str(line.quote_token), "name": "A quote",
                       "detail": "", "image_url": None, "qty": 1}
            else:
                price, problem = quote.final_price, _quote_problem(quote)
                photo = photo or _from_photo(quote)
                row = {"id": line.pk, "kind": "quote", "quote": str(line.quote_token), "name": _quote_name(quote),
                       "detail": _quote_detail(quote), "image_url": _quote_image(quote), "qty": 1}
        changed = price is not None and price != line.seen_price
        line_total = charged(price, line.qty, gst_pct) if price is not None else None
        row.update(unit_price=str(price) if price is not None else None,
                   line_total=str(line_total) if line_total is not None else None,
                   problem=problem, price_changed=str(line.seen_price) if changed else None)
        if line_total is not None:  # what the order would cost; `can_checkout` says whether it can be ordered now
            total += line_total
        ok = ok and problem is None and price is not None
        out.append(row)
    return {"lines": out, "total": str(total), "can_checkout": ok, "photo": photo}


@transaction.atomic
def add_line(account: StoreAccount, *, product=None, qty=1, quote=None) -> None:
    """Put a listed product (adding to the qty already there, at most 20) or an orderable quote in the cart."""
    StoreAccount.objects.select_for_update().filter(pk=account.pk).first()
    if (product is None) == (quote is None):
        raise _invalid({"product": ["Send a product or a quote."]})
    if StoreCartLine.objects.filter(account=account).count() >= MAX_LINES:
        raise _invalid({"cart": [f"At most {MAX_LINES} lines in a cart."]})
    if product is not None:
        from . import design_stock

        found, price = _listed_product(product), None
        if found is not None:
            price = found.store_price
        else:
            found, design = design_stock.find(product)
            price = design["price"] if design else None
        if found is None:
            raise NotFound("Product not found.")
        line = StoreCartLine.objects.filter(account=account, product=found).first()
        if line is None:
            StoreCartLine.objects.create(account=account, product=found, qty=min(qty, MAX_QTY),
                                         seen_price=price)
        else:
            line.qty = min(line.qty + qty, MAX_QTY)
            line.save(update_fields=["qty", "updated_at"])
        return
    found = _find_quote(quote)
    if found is None:
        raise NotFound("Quote not found.")
    why = _quote_problem(found)
    if why:
        raise DomainError("quote_not_orderable", why, {"quote": str(quote)})
    StoreCartLine.objects.get_or_create(account=account, quote_token=found.token,
                                        defaults={"seen_price": found.final_price})


def _own_line(account, line_id) -> StoreCartLine:
    line = StoreCartLine.objects.filter(account=account, pk=line_id).first()
    if line is None:
        raise NotFound("Cart line not found.")
    return line


def set_qty(account: StoreAccount, line_id, qty: int) -> None:
    line = _own_line(account, line_id)
    if line.quote_token:
        raise _invalid({"qty": ["A made-to-order piece is one of a kind."]})
    line.qty = min(qty, MAX_QTY)
    line.save(update_fields=["qty", "updated_at"])


def remove_line(account: StoreAccount, line_id) -> None:
    _own_line(account, line_id).delete()


def merge(account: StoreAccount, lines: list[dict]) -> int:
    """The browser's cart (kept while signed out) into the account's at sign-in: lines that cannot be added (off
    sale, a quote gone or ordered) are skipped. Returns how many were added."""
    added = 0
    for raw in lines[:MAX_LINES]:
        try:
            if raw.get("product"):
                add_line(account, product=str(raw["product"]), qty=max(1, min(int(raw.get("qty") or 1), MAX_QTY)))
            elif raw.get("quote"):
                add_line(account, quote=str(raw["quote"]))
            else:
                continue
            added += 1
        except (DomainError, NotFound, ValueError, TypeError):
            continue
    return added


# ---- checkout --------------------------------------------------------------------------------------------------

def charged(price: Decimal, qty: int, gst_pct: Decimal) -> Decimal:
    """What a line costs in the order, to the paisa: its GST-inclusive unit price split into net and GST
    (`gst_split`), then the line's GST rounded as `create_order` rounds it. The cart's total is the sum, so it is
    exactly what the order charges."""
    from apps.sales.services import money

    from .services import gst_split

    net, _ = gst_split(price, gst_pct)
    return net * qty + money(net * qty * gst_pct / 100)


def _unpaid_cart_order(account):
    """The account's cart order still waiting for payment, or None: one at a time, so unpaid orders never hold the
    shop's stock without limit."""
    from apps.sales.models import SalesOrder

    from .services import WEBSITE

    return (SalesOrder.objects.filter(customer__store_account=account, channel__code=WEBSITE,
                                      channel_order_ref__startswith="C", status=SalesOrder.Status.NEW,
                                      payment_status=SalesOrder.Payment.PENDING)
            .order_by("-id").first())


def checkout(*, account: StoreAccount, name, phone, address: dict, expected_total: Decimal) -> dict:
    """One order for the whole cart (see the module note), at the total the customer saw (`expected_total`, the
    cart's total): a different one is 409 `price_changed` (read the cart again). 400 `cart_empty`; 409
    `unpaid_order` while an earlier cart order waits for payment (`fields.public_token`); 409 naming the line
    (`fields.line`): `out_of_stock`, `not_on_sale`, `quote_gone` or a quote's own refusal. Locks: the account,
    then the products in id order (as `confirm_order` locks lots), then the quotes. Returns the checkout details;
    a payment gateway failure keeps the order (pay it from the account)."""
    from apps.catalog.models import Product
    from apps.catalog.shop import listable_problem
    from apps.core.services import get_decimal, store_payment_mode
    from apps.honeycomb import services as honeycomb
    from apps.honeycomb.models import HoneycombQuote
    from apps.inventory import services as inventory
    from apps.sales import services as sales
    from apps.sales.models import Channel, SalesOrder

    from . import accounts, services
    from .services import WEBSITE, gst_split

    # an expiry is committed on its own, so a refusal below cannot undo it
    for token in StoreCartLine.objects.filter(account=account, quote_token__isnull=False) \
            .values_list("quote_token", flat=True):
        quote = _find_quote(token)
        if isinstance(quote, HoneycombQuote):
            honeycomb.refresh_quote(token)
        elif quote is not None:
            services._refresh_state(token)

    def refuse(exc_or_code, message=None, line=None, **fields):
        if isinstance(exc_or_code, DomainError):
            return DomainError(exc_or_code.code, exc_or_code.message, {**exc_or_code.fields, "line": line},
                               status_code=exc_or_code.status_code)
        return DomainError(exc_or_code, message, {"line": line, **fields})

    with transaction.atomic():
        StoreAccount.objects.select_for_update().filter(pk=account.pk).first()  # one checkout at a time
        lines = list(StoreCartLine.objects.filter(account=account))
        if not lines:
            raise DomainError("cart_empty", "Your cart is empty.", {}, status_code=400)
        unpaid = _unpaid_cart_order(account)
        if unpaid is not None:
            raise DomainError("unpaid_order", f"Order {unpaid.order_no} is still waiting for payment: pay or cancel "
                              "it in your account first.", {"public_token": str(unpaid.public_token)})
        channel = Channel.objects.filter(code=WEBSITE).first()
        if channel is None or not channel.active:
            raise DomainError("store_not_configured", "The Website channel is missing or inactive",
                              {"channel": WEBSITE})
        gst_pct = get_decimal("store_gst_pct")
        product_lines = sorted((ln for ln in lines if ln.product_id), key=lambda ln: ln.product_id)
        quote_lines = sorted((ln for ln in lines if not ln.product_id), key=lambda ln: str(ln.quote_token))
        items, quotes, total = [], [], Decimal("0")
        from . import design_stock

        for line in product_lines:
            product = Product.objects.select_for_update().get(pk=line.product_id)
            if product.shop_published and not listable_problem(product):
                price = product.store_price
            else:  # a ready-made design's stock product sells at the design's price while it is on sale (#361)
                design = design_stock.offer(product, lock=True)
                if design is None:
                    raise refuse("not_on_sale", f"{product.name} is no longer on sale.", line.pk)
                price = design["price"]
            net, _gst = gst_split(price, gst_pct)
            items.append((line, {"product": product, "qty": line.qty, "unit_price": net, "gst_rate": gst_pct}))
            total += charged(price, line.qty, gst_pct)
        for line in quote_lines:
            quote = _find_quote(line.quote_token, lock=True)
            if quote is None:
                raise refuse("quote_gone", "A quote in your cart is gone; remove it.", line.pk)
            try:
                services.check_orderable(quote)
            except DomainError as exc:
                raise refuse(exc, line=line.pk) from None
            net, _gst = gst_split(quote.final_price, gst_pct)
            items.append((line, {**services.quote_item(quote), "qty": 1, "unit_price": net, "gst_rate": gst_pct}))
            total += charged(quote.final_price, 1, gst_pct)
            quotes.append(quote)
        if total != expected_total:
            raise DomainError("price_changed", "A price in your cart changed; check the new total and order again.",
                              {"total": str(total)})
        customer = services._website_customer(name=name, phone=phone, email=account.email, address=address,
                                              account=account)
        accounts.remember_address(account, name=name, phone=phone, address=address)
        order = sales.create_order(actor=None, channel=channel, customer=customer,
                                   channel_order_ref=f"C{secrets.token_hex(6).upper()}", shipping_fee=0,
                                   items=[item for _, item in items])
        order.payment_mode = store_payment_mode()
        order.save(update_fields=["payment_mode", "updated_at"])
        order_items = {i.product_id: i for i in order.items.select_related("product")}
        for line in product_lines:  # products in id order: the same lot order as confirm_order
            order_item = order_items[line.product_id]
            try:
                inventory.reserve(actor=None, order_item=order_item)
            except DomainError as exc:
                if exc.code != "insufficient_stock":
                    raise
                left = order_item.qty - exc.fields.get("shortfall", 0)
                raise DomainError("out_of_stock", f"Only {left} of {order_item.product.name} left."
                                  if left > 0 else f"{order_item.product.name} is out of stock.",
                                  {"line": line.pk, "available": left}) from None
        for quote in quotes:
            services.mark_ordered(quote)
        StoreCartLine.objects.filter(account=account).delete()
        if order.payment_mode == SalesOrder.Mode.OFFLINE:
            transaction.on_commit(lambda pk=order.pk: services._queue_order_received(pk))
    if order.payment_mode == SalesOrder.Mode.OFFLINE:
        return services._checkout_view(SalesOrder.objects.select_related("customer").get(pk=order.pk))
    try:
        return services._checkout_view(services._open_payment(order.pk))
    except DomainError as exc:
        raise DomainError(exc.code, f"{exc.message} Your order {order.order_no} is saved: pay it from your account.",
                          {**exc.fields, "public_token": str(order.public_token)},
                          status_code=exc.status_code) from None


def pay_order(*, account: StoreAccount, public_token) -> dict:
    """Open the payment again for one of the account's own website orders still waiting for it (an online one; a
    payment window closed, the gateway down at checkout). 404 for anyone else's."""
    from apps.sales.models import SalesOrder

    from . import services
    from .services import WEBSITE

    order = SalesOrder.objects.select_related("customer").filter(
        public_token=public_token, channel__code=WEBSITE, customer__store_account=account).first()
    if order is None:
        raise NotFound("Order not found.")
    if order.status != SalesOrder.Status.NEW or order.payment_status != SalesOrder.Payment.PENDING:
        raise DomainError("not_payable", "This order is not waiting for payment.", {"status": order.status})
    if order.payment_mode == SalesOrder.Mode.OFFLINE:
        return services._checkout_view(order)
    return services._checkout_view(services._open_payment(order.pk))


# ---- the wishlist ----------------------------------------------------------------------------------------------

def wishlist(account: StoreAccount) -> list[dict]:
    """The saved things that are still on sale (others are kept, shown as off sale)."""
    from apps.catalog.shop import listed_products, photos_of
    from apps.core import storage

    from .services import _published_designs

    rows = list(StoreWishlistItem.objects.filter(account=account).select_related("product", "honeycomb_design"))
    product_ids = [r.product_id for r in rows if r.product_id]
    listed = set(listed_products().filter(pk__in=product_ids).values_list("pk", flat=True))
    designs = set(_published_designs().filter(pk__in=product_ids).values_list("pk", flat=True))
    out = []
    for r in rows:
        if r.product_id:
            p = r.product
            if p.is_design:
                on_sale, link = p.pk in designs, f"/designs/lithophane?d={p.pk}"
                image = storage.download_url(p.design_image_key) if p.design_image_key else None
            else:
                on_sale, link = p.pk in listed, f"/shop/{p.sku}"
                photos = photos_of(p) if on_sale else []
                image = storage.download_url(photos[0].key) if photos else None
            out.append({"id": r.pk, "kind": "design" if p.is_design else "product", "name": p.name,
                        "price": str(p.store_price) if p.store_price and not p.is_design else None,
                        "link": link, "image_url": image, "on_sale": on_sale})
        else:
            d = r.honeycomb_design
            on_sale = d.published and d.active
            out.append({"id": r.pk, "kind": "honeycomb_design", "name": d.name, "price": None,
                        "link": f"/designs/honeycomb/{d.pk}", "image_url": None, "on_sale": on_sale})
    return out


@transaction.atomic
def add_to_wishlist(account: StoreAccount, *, product=None, honeycomb_design=None) -> None:
    from apps.catalog.shop import listed_products
    from apps.honeycomb.models import HoneycombDesign

    from .services import _published_designs

    if (product is None) == (honeycomb_design is None):
        raise _invalid({"product": ["Send a product or a honeycomb design."]})
    StoreAccount.objects.select_for_update().filter(pk=account.pk).first()  # a double click adds it once
    if product is not None:
        found = listed_products().filter(sku=product).first() or _published_designs().filter(sku=product).first()
        if found is None:
            raise NotFound("Product not found.")
        StoreWishlistItem.objects.get_or_create(account=account, product=found)
        return
    design = HoneycombDesign.objects.filter(pk=honeycomb_design, published=True, active=True).first()
    if design is None:
        raise NotFound("Design not found.")
    StoreWishlistItem.objects.get_or_create(account=account, honeycomb_design=design)


def remove_from_wishlist(account: StoreAccount, item_id) -> None:
    item = StoreWishlistItem.objects.filter(account=account, pk=item_id).first()
    if item is None:
        raise NotFound("Not in your wishlist.")
    item.delete()
