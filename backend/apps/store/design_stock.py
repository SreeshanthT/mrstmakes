"""Ready-made designs printed ahead and kept in stock (#361): the cart sells a design's stock product at the
design's own price while the design is on sale at that frame, and never lists it on /shop."""


def offer(product, *, lock=False):
    """{price, name, image_key, design} for a design's stock product the store sells now, else None (not one, the
    product inactive, or the design off sale at its frame). `lock` at checkout."""
    from apps.honeycomb.services import design_stock_offer

    return design_stock_offer(product, lock=lock)


def link(product, found) -> str:
    """Where a cart line points: the design's page for a design printed ahead, else the shop page."""
    return f"/designs/honeycomb/{found['design']}" if found else f"/shop/{product.sku}"


def find(sku):
    """The design stock product with this SKU and its offer, or (None, None)."""
    from apps.catalog.models import Product

    product = Product.objects.filter(sku=sku, honeycomb_design_stock__isnull=False, active=True,
                                     deleted_at__isnull=True).first()
    if product is None:
        return None, None
    found = offer(product)
    return (product, found) if found else (None, None)
