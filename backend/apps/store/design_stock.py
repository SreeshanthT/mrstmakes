"""Ready-made designs printed ahead and kept in stock (#361 honeycomb per frame, #362 lithophane per size): the cart
sells a design's stock product at the design's own price while the design is on sale there, and the shop never lists
it."""
from django.db.models import Q

LINKED = Q(honeycomb_design_stock__isnull=False) | Q(design_slice_stock__isnull=False)


def offer(product, *, lock=False):
    """{price, name, image_key, link} for a design's stock product the store sells now, else None (not one, the
    product inactive, or the design off sale there). `lock` at checkout."""
    from apps.catalog.services import slice_stock_offer
    from apps.honeycomb.services import design_stock_offer

    return design_stock_offer(product, lock=lock) or slice_stock_offer(product, lock=lock)


def is_design_stock(product) -> bool:
    from apps.catalog.models import Product

    return Product.objects.filter(LINKED, pk=product.pk).exists()


def link(product, found) -> str:
    """Where a cart line points: the design's page for a design printed ahead, else the shop page."""
    return found["link"] if found else f"/shop/{product.sku}"


def find(sku):
    """The design stock product with this SKU and its offer, or (None, None)."""
    from apps.catalog.models import Product

    product = Product.objects.filter(LINKED, sku=sku, active=True, deleted_at__isnull=True).first()
    if product is None:
        return None, None
    found = offer(product)
    return (product, found) if found else (None, None)
