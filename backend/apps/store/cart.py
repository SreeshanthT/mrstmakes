"""A signed-in customer's cart and wishlist (docs/04 "Cart", docs/06 "/store/cart/"; #339).

A cart line is a listed stocked product × qty, or a priced quote (a lithophane, a honeycomb, a ready-made design's).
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
    from apps.catalog.shop import _listed

    return _listed().filter(sku=sku).first()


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


def _quote_problem(quote) -> str | None:
    from .services import check_orderable

    try:
        check_orderable(quote)
    except DomainError as exc:
        return exc.message
    return None


# ---- the cart --------------------------------------------------------------------------------------------------

def read_cart(account: StoreAccount) -> dict:
    """Every line priced and checked now: {lines, total, can_checkout}. A price changed since the line was added is
    flagged once, then remembered."""
    from apps.catalog.shop import _photos
    from apps.core import storage
    from apps.inventory.services import available_by_product

    lines = list(StoreCartLine.objects.filter(account=account).select_related("product"))
    stock = available_by_product([ln.product_id for ln in lines if ln.product_id])
    listed = set()
    if stock:
        from apps.catalog.shop import _listed

        listed = set(_listed().filter(pk__in=list(stock)).values_list("pk", flat=True))
    out, total, ok = [], Decimal("0"), bool(lines)
    for line in lines:
        if line.product_id:
            p = line.product
            price = p.store_price
            available = stock.get(p.pk, 0)
            problem = None
            if p.pk not in listed:
                problem = "No longer on sale."
            elif available <= 0:
                problem = "Out of stock."
            elif available < line.qty:
                problem = f"Only {available} left."
            photos = _photos(p) if p.pk in listed else []
            row = {"id": line.pk, "kind": "product", "sku": p.sku, "name": p.name, "detail": "",
                   "image_url": storage.download_url(photos[0].key) if photos else None, "qty": line.qty,
                   "available": max(available, 0)}
        else:
            quote = _find_quote(line.quote_token)
            if quote is None:
                price, problem = None, "This quote is gone; start a new one."
                row = {"id": line.pk, "kind": "quote", "quote": str(line.quote_token), "name": "A quote",
                       "detail": "", "image_url": None, "qty": 1}
            else:
                price, problem = quote.final_price, _quote_problem(quote)
                row = {"id": line.pk, "kind": "quote", "quote": str(line.quote_token), "name": _quote_name(quote),
                       "detail": _quote_detail(quote), "image_url": _quote_image(quote), "qty": 1}
        changed = price is not None and price != line.seen_price
        row.update(unit_price=str(price) if price is not None else None,
                   line_total=str(price * line.qty) if price is not None else None,
                   problem=problem, price_changed=str(line.seen_price) if changed else None)
        if changed:
            StoreCartLine.objects.filter(pk=line.pk).update(seen_price=price)
        if price is not None and problem is None:
            total += price * line.qty
        ok = ok and problem is None and price is not None
        out.append(row)
    return {"lines": out, "total": str(total), "can_checkout": ok}


@transaction.atomic
def add_line(account: StoreAccount, *, product=None, qty=1, quote=None) -> None:
    """Put a listed product (adding to the qty already there, at most 20) or an orderable quote in the cart."""
    StoreAccount.objects.select_for_update().filter(pk=account.pk).first()
    if (product is None) == (quote is None):
        raise _invalid({"product": ["Send a product or a quote."]})
    if StoreCartLine.objects.filter(account=account).count() >= MAX_LINES:
        raise _invalid({"cart": [f"At most {MAX_LINES} lines in a cart."]})
    if product is not None:
        found = _listed_product(product)
        if found is None:
            raise NotFound("Product not found.")
        line = StoreCartLine.objects.filter(account=account, product=found).first()
        if line is None:
            StoreCartLine.objects.create(account=account, product=found, qty=min(qty, MAX_QTY),
                                         seen_price=found.store_price)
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

def checkout(*, account: StoreAccount, name, phone, address: dict) -> dict:
    """One order for the whole cart (see the module note). 400 `cart_empty`; 409 naming the line (`fields.line`):
    `out_of_stock`, `not_on_sale`, `price_changed` (the cart shows the new price; checking out again takes it), or
    a quote's own refusal. Returns the checkout details (as the single-quote order)."""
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
        lines = list(StoreCartLine.objects.filter(account=account).order_by("id"))
        if not lines:
            raise DomainError("cart_empty", "Your cart is empty.", {}, status_code=400)
        channel = Channel.objects.filter(code=WEBSITE).first()
        if channel is None or not channel.active:
            raise DomainError("store_not_configured", "The Website channel is missing or inactive",
                              {"channel": WEBSITE})
        gst_pct = get_decimal("store_gst_pct")
        items, quotes, changed = [], [], False
        for line in lines:
            if line.product_id:
                product = Product.objects.select_for_update().get(pk=line.product_id)
                why = listable_problem(product) if product.shop_published else "No longer on sale."
                if why:
                    raise refuse("not_on_sale", f"{product.name} is no longer on sale.", line.pk)
                price = product.store_price
                net, _gst = gst_split(price, gst_pct)
                items.append((line, {"product": product, "qty": line.qty, "unit_price": net, "gst_rate": gst_pct}))
            else:
                quote = _find_quote(line.quote_token, lock=True)
                if quote is None:
                    raise refuse("quote_gone", "A quote in your cart is gone; remove it.", line.pk)
                try:
                    services.check_orderable(quote)
                except DomainError as exc:
                    raise refuse(exc, line=line.pk) from None
                price = quote.final_price
                net, _gst = gst_split(price, gst_pct)
                items.append((line, {**services.quote_item(quote), "qty": 1, "unit_price": net, "gst_rate": gst_pct}))
                quotes.append(quote)
            if price != line.seen_price:
                line.seen_price = price
                line.save(update_fields=["seen_price", "updated_at"])
                changed = True
    if changed:  # refused after the transaction, so the new prices stay remembered
        raise DomainError("price_changed", "A price in your cart changed; check the new total and order again.",
                          {}, status_code=409)

    with transaction.atomic():
        StoreAccount.objects.select_for_update().filter(pk=account.pk).first()
        # the lines may have changed between the two transactions: check them again, now to the end
        lines = list(StoreCartLine.objects.filter(account=account).order_by("id"))
        if [ln.pk for ln in lines] != [ln.pk for ln, _ in items]:
            raise DomainError("cart_changed", "Your cart changed; check it and order again.", {}, status_code=409)
        for line, item in items:
            if line.product_id:
                Product.objects.select_for_update().get(pk=line.product_id)
            else:
                quote = _find_quote(line.quote_token, lock=True)
                services.check_orderable(quote)
        customer = services._website_customer(name=name, phone=phone, email=account.email, address=address,
                                              account=account)
        accounts.remember_address(account, name=name, phone=phone, address=address)
        order = sales.create_order(actor=None, channel=channel, customer=customer,
                                   channel_order_ref=f"C{secrets.token_hex(6).upper()}", shipping_fee=0,
                                   items=[item for _, item in items])
        order.payment_mode = store_payment_mode()
        order.save(update_fields=["payment_mode", "updated_at"])
        by_product = {}
        for order_item in order.items.select_related("product"):
            by_product.setdefault(order_item.product_id, []).append(order_item)
        for line, item in items:
            if not line.product_id:
                continue
            order_item = by_product[line.product_id].pop(0)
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
            services.mark_ordered(_find_quote(quote.token, lock=True))
        StoreCartLine.objects.filter(account=account).delete()
        if order.payment_mode == SalesOrder.Mode.OFFLINE:
            transaction.on_commit(lambda pk=order.pk: services._queue_order_received(pk))
    if order.payment_mode == SalesOrder.Mode.OFFLINE:
        return services._checkout_view(SalesOrder.objects.select_related("customer").get(pk=order.pk))
    return services._checkout_view(services._open_payment(order.pk))


# ---- the wishlist ----------------------------------------------------------------------------------------------

def wishlist(account: StoreAccount) -> list[dict]:
    """The saved things that are still on sale (others are kept, shown as off sale)."""
    from apps.catalog.shop import _listed, _photos
    from apps.core import storage

    from .services import _published_designs

    rows = list(StoreWishlistItem.objects.filter(account=account).select_related("product", "honeycomb_design"))
    product_ids = [r.product_id for r in rows if r.product_id]
    listed = set(_listed().filter(pk__in=product_ids).values_list("pk", flat=True))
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
                photos = _photos(p) if on_sale else []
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


def add_to_wishlist(account: StoreAccount, *, product=None, honeycomb_design=None) -> None:
    from apps.catalog.shop import _listed
    from apps.honeycomb.models import HoneycombDesign

    from .services import _published_designs

    if (product is None) == (honeycomb_design is None):
        raise _invalid({"product": ["Send a product or a honeycomb design."]})
    if product is not None:
        found = _listed().filter(sku=product).first() or _published_designs().filter(sku=product).first()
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
