"""Ready-made designs printed ahead and kept in stock (#361): the cart sells a design's stock product at the
design's own price while the design is on sale at that frame, and never lists it on /shop."""


def offer(product):
    """{price, name, image_key} for a design's stock product the store sells now, else None (not one, or the
    design is off sale at its frame)."""
    from apps.honeycomb.services import design_stock_offer

    return design_stock_offer(product)


def find(sku):
    """The design stock product with this SKU and its offer, or (None, None)."""
    from apps.catalog.models import Product

    product = Product.objects.filter(sku=sku, honeycomb_design_stock__isnull=False).first()
    if product is None:
        return None, None
    found = offer(product)
    return (product, found) if found else (None, None)
