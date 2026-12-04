"""#244: the honeycomb catalog product and the old app's six default frame sizes (docs/honeycomb.md)."""
from decimal import Decimal

from django.db import migrations

SKU = "HONEYCOMB"
SIZES = [  # name, shape, art width x height (portrait), sort order
    ("Small", "rect", 120, 150, 10),
    ("Medium", "rect", 180, 225, 20),
    ("Large", "rect", 228, 285, 30),
    ("Medium", "hexagon", 180, 208, 40),
    ("Medium", "circle", 200, 200, 50),
    ("Medium oval", "circle", 170, 210, 60),
]


def seed(apps, schema_editor):
    Product = apps.get_model("catalog", "Product")
    FrameSize = apps.get_model("honeycomb", "FrameSize")
    product = Product.objects.filter(sku=SKU).first()
    if product is not None and (product.category != "honeycomb" or product.tracking_level != "unit"):
        raise RuntimeError(f"Product {SKU} exists but is not a unit-tracked honeycomb product: fix or rename it, "
                           "then migrate again")
    if product is None:
        product = Product.objects.create(sku=SKU, name="Honeycomb wall art", category="honeycomb",
                                         tracking_level="unit")
    for name, shape, w, h, order in SIZES:
        if not FrameSize.objects.filter(name__iexact=name, shape=shape).exists():
            FrameSize.objects.create(name=name, shape=shape, art_width_mm=Decimal(w), art_height_mm=Decimal(h),
                                     frame_width_mm=Decimal("12"), product=product, sort_order=order)


def unseed(apps, schema_editor):
    FrameSize = apps.get_model("honeycomb", "FrameSize")
    Product = apps.get_model("catalog", "Product")
    for name, shape, *_ in SIZES:
        FrameSize.objects.filter(product__sku=SKU, name=name, shape=shape).delete()
    if not FrameSize.objects.filter(product__sku=SKU).exists():
        Product.objects.filter(sku=SKU, category="honeycomb").delete()


class Migration(migrations.Migration):
    dependencies = [("honeycomb", "0001_frame_size"), ("catalog", "0013_honeycomb_category")]
    operations = [migrations.RunPython(seed, unseed)]
