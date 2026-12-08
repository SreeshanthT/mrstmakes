"""Black & white honeycomb gets the same frames as the all-black honeycomb. Each honeycomb frame is copied as a duo
frame with the same sizes, product, profiles, stands and bill of materials (as 0014 did for line art); a size
already added as a duo frame in the panel is kept and used. Duo quotes and design prices still pointing at an all-black
frame move to the copy. A printed part's sliced file is not shared: the copy keeps its numbers as typed ones."""
from django.db import migrations

COPIED = ("name", "shape", "art_width_mm", "art_height_mm", "frame_width_mm", "allow_portrait", "allow_landscape",
          "addon_name", "product_id", "process_profile_id", "filament_profile_id", "white_filament_profile_id",
          "stand_portrait_id", "stand_landscape_id", "active", "sort_order")
LINE_FIELDS = ("kind", "component_id", "qty", "name", "source", "grams", "minutes", "filament_cost_per_kg",
               "sort_order")


def _is_duo(settings) -> bool:
    return (settings or {}).get("style") == "duo"


def forward(apps, schema_editor):
    Frame = apps.get_model("honeycomb", "FrameSize")
    Quote = apps.get_model("honeycomb", "HoneycombQuote")
    Price = apps.get_model("honeycomb", "HoneycombDesignPrice")
    Line = apps.get_model("catalog", "BomLine")
    for frame in Frame.objects.filter(style="honeycomb").order_by("pk"):
        copy = Frame.objects.filter(style="duo", name__iexact=frame.name, shape=frame.shape).first()
        if copy is None:
            copy = Frame.objects.create(style="duo", **{f: getattr(frame, f) for f in COPIED})
            for line in Line.objects.filter(frame_size=frame).order_by("sort_order", "pk"):
                values = {f: getattr(line, f) for f in LINE_FIELDS}
                if values["kind"] == "printed" and values["source"] == "file":
                    # a file part's numbers stay, as typed ones; a part still waiting for its file has none to keep
                    if values["grams"] is None or values["minutes"] is None:
                        continue
                    values["source"] = "typed"
                Line.objects.create(frame_size=copy, **values)
        for quote in Quote.objects.filter(frame=frame).only("pk", "settings"):
            if _is_duo(quote.settings):
                Quote.objects.filter(pk=quote.pk).update(frame=copy)
        for price in Price.objects.filter(frame=frame).select_related("design"):
            if _is_duo(price.design.settings) and not Price.objects.filter(design=price.design, frame=copy).exists():
                Price.objects.filter(pk=price.pk).update(frame=copy)


def backward(apps, schema_editor):
    Frame = apps.get_model("honeycomb", "FrameSize")
    Quote = apps.get_model("honeycomb", "HoneycombQuote")
    Price = apps.get_model("honeycomb", "HoneycombDesignPrice")
    for copy in Frame.objects.filter(style="duo"):
        original = Frame.objects.filter(style="honeycomb", name__iexact=copy.name, shape=copy.shape).first()
        if original is None:
            continue  # a duo frame with no all-black twin was added in the panel: it stays
        Quote.objects.filter(frame=copy).update(frame=original)
        for price in Price.objects.filter(frame=copy):
            if not Price.objects.filter(design_id=price.design_id, frame=original).exists():
                Price.objects.filter(pk=price.pk).update(frame=original)
        copy.delete()


class Migration(migrations.Migration):
    dependencies = [("honeycomb", "0019_design_stock_product"), ("catalog", "0023_shop")]
    operations = [migrations.RunPython(forward, backward)]
