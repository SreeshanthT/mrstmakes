"""The shop (#338): our stocked products on the store, at the price the Owner sets (docs/04 "The shop", docs/06).

A product is listed when the Owner gives it a store price (MRP, GST included) and lists it. Only a batch-tracked
product with a photo can be listed (it is sold from stock), never a ready-made design. The panel shows the Website's
suggested price beside the store price: from the latest QC'd batch's real cost, else from the print configuration's
grams and minutes (#335). The store reads only listed, active products with a photo, and never a cost."""
from decimal import Decimal

from django.db import transaction
from rest_framework.exceptions import NotFound

from apps.core import audit
from apps.core.exceptions import DomainError

from .models import Product, ProductImage

MAX_PRICE = Decimal("1000000")


def _invalid(fields: dict) -> DomainError:
    return DomainError("validation_error", "Some inputs are not valid", fields, status_code=400)


def listable_problem(product: Product) -> str | None:
    """Why this product cannot be listed in the shop, or None."""
    if product.deleted_at is not None or not product.active:
        return "Only an active product can be listed."
    if product.is_design:
        return "A ready-made design is sold from its own page, not the shop."
    from apps.store.design_stock import is_design_stock

    if is_design_stock(product):  # sold at the design's price from the design's page (#361, #362)
        return "A ready-made design printed ahead is sold from the design's page, not the shop."
    if product.tracking_level != Product.Tracking.BATCH:
        return "Only a batch-tracked product, sold from stock, can be listed."
    if not product.store_price:
        return "Set a store price first."  # after the reasons no price can fix
    if not product.images.filter(ready=True).exists():
        return "Add a photo first."
    return None


@transaction.atomic
def set_shop(*, actor, product_id, store_price=..., shop_published=None) -> Product:
    """Set the store price (None clears it, which unlists) and list or unlist the product. Audited."""
    product = Product.objects.select_for_update().filter(pk=product_id, deleted_at__isnull=True).first()
    if product is None:
        raise NotFound("Product not found.")
    before = {"store_price": str(product.store_price) if product.store_price else None,
              "shop_published": product.shop_published}
    if store_price is not ...:
        if store_price is not None and not (Decimal("1") <= store_price < MAX_PRICE):
            raise _invalid({"store_price": ["From ₹1 up to ₹9,99,999."]})
        product.store_price = store_price
        if store_price is None:
            product.shop_published = False
    if shop_published is not None:
        product.shop_published = shop_published
    if product.shop_published:
        why = listable_problem(product)
        if why:
            raise _invalid({"shop_published": [why]})
    product.save(update_fields=["store_price", "shop_published", "updated_at"])
    after = {"store_price": str(product.store_price) if product.store_price else None,
             "shop_published": product.shop_published}
    changed = [k for k in after if after[k] != before[k]]
    if changed:
        audit.log(actor, "update", "catalog_product", product.pk, {k: before[k] for k in changed},
                  {k: after[k] for k in changed})
    return product


def unlist_if_unlistable(*, actor, product: Product) -> None:
    """A listed product that stopped being listable (made inactive or unit-tracked, became a design, lost its last
    photo) is unlisted, audited, so the panel never shows "Listed" for something the store hides. Listing it again is
    the Owner's choice."""
    if product.shop_published and listable_problem(product):
        Product.objects.filter(pk=product.pk).update(shop_published=False)
        product.shop_published = False
        audit.log(actor, "update", "catalog_product", product.pk, {"shop_published": True},
                  {"shop_published": False, "reason": listable_problem(product)})


def suggested_store_price(product: Product, cache: dict | None = None) -> dict | None:
    """The Website's suggested price, GST included: {"price", "from": "batch" | "estimate"}, or None when nothing can
    price it yet. From the latest QC'd batch's cost per good unit, else from the print configuration."""
    from apps.sales.models import Channel
    from apps.sales.services import _price_tail, _setting, _unit_extras, latest_cost_batch

    from . import media

    cache = {} if cache is None else cache
    try:
        if "website" not in cache:
            cache["website"] = Channel.objects.filter(code="website", active=True).first()
        channel = cache["website"]
        if channel is None:
            return None
        batch = latest_cost_batch(product)
        if batch is not None:
            from apps.production.services import cost_per_good_unit

            steps = {"cost_per_good_unit": cost_per_good_unit(batch), **_unit_extras()}
            price = _price_tail(steps, channel, store_gst_rate=_setting("store_gst_pct") / 100)["suggested_price"]
            return {"price": price, "from": "batch"}
        price = media.estimated_price(product, cache.setdefault("estimate", {}))
        return None if price is None else {"price": price, "from": "estimate"}
    except DomainError:
        return None


# ---- the store's side ------------------------------------------------------------------------------------------

def listed_products():
    return (Product.objects.filter(shop_published=True, active=True, deleted_at__isnull=True, is_design=False,
                                   tracking_level=Product.Tracking.BATCH, store_price__isnull=False,
                                   images__ready=True)
            .distinct())


def photos_of(product) -> list:
    return sorted((i for i in product.images.all() if i.ready), key=lambda i: (i.sort_order, i.pk))


def shop_rows(category: str | None = None) -> list[dict]:
    """The listed products, in the shop's category order, then by name: first photo, price, in stock. No costs."""
    from django.db.models import Prefetch

    from apps.core import storage
    from apps.inventory.services import available_by_product

    rows = listed_products().prefetch_related(Prefetch("images", queryset=ProductImage.objects.filter(ready=True)))
    if category:
        rows = rows.filter(category=category)
    order = {c: i for i, c in enumerate(Product.Category.values)}
    rows = sorted(rows, key=lambda p: (order.get(p.category, len(order)), p.name.lower(), p.pk))
    stock = available_by_product([p.pk for p in rows])
    out = []
    for p in rows:
        photos = photos_of(p)
        if not photos:  # its last photo went between the two queries
            continue
        photo = photos[0]
        out.append({"sku": p.sku, "name": p.name, "category": p.category, "price": str(p.store_price),
                    "image_url": storage.download_url(photo.key), "image_alt": photo.alt or p.name,
                    "in_stock": stock.get(p.pk, 0) > 0})
    return out


def shop_product(sku: str) -> dict:
    """One listed product: every photo, description, specs, price and stock state. 404 when not listed."""
    from apps.core import storage
    from apps.inventory.services import available_by_product

    product = listed_products().filter(sku=sku).prefetch_related("images").first()
    if product is None:
        raise NotFound("Product not found.")
    available = available_by_product([product.pk]).get(product.pk, 0)
    return {"sku": product.sku, "name": product.name, "category": product.category, "price": str(product.store_price),
            "description": product.store_description, "specs": product.specs,
            "images": [{"url": storage.download_url(i.key), "alt": i.alt or product.name} for i in photos_of(product)],
            "in_stock": available > 0, "few_left": 0 < available <= 3}


def shop_categories() -> list[str]:
    """The categories that have a listed product, in the shop's order."""
    found = set(listed_products().values_list("category", flat=True))
    return [c for c in Product.Category.values if c in found]
