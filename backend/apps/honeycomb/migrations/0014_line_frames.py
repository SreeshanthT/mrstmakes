"""Each honeycomb product has its own frames (#327). The frames that exist become the all-black honeycomb's
(desk stand); each is copied as a line-art frame with the same sizes, product, profiles and bill of materials, and
the line-art quotes and design prices move to the copies, so nothing on sale disappears. Black & white frames are
added in the panel. A printed part's sliced file is not shared: the copy keeps its numbers as typed ones."""
from django.db import migrations

COPIED = ("name", "shape", "art_width_mm", "art_height_mm", "frame_width_mm", "allow_portrait", "allow_landscape",
          "addon_name", "product_id", "process_profile_id", "filament_profile_id", "white_filament_profile_id",
          "active", "sort_order")
LINE_FIELDS = ("kind", "component_id", "qty", "name", "source", "grams", "minutes", "filament_cost_per_kg",
               "sort_order")


def _is_line(settings) -> bool:
    return (settings or {}).get("style") == "line"


def forward(apps, schema_editor):
    Frame = apps.get_model("honeycomb", "FrameSize")
    Quote = apps.get_model("honeycomb", "HoneycombQuote")
    Price = apps.get_model("honeycomb", "HoneycombDesignPrice")
    Line = apps.get_model("catalog", "BomLine")
    for frame in Frame.objects.filter(style="honeycomb").order_by("pk"):
        copy = Frame.objects.create(style="line", **{f: getattr(frame, f) for f in COPIED})
        for line in Line.objects.filter(frame_size=frame).order_by("sort_order", "pk"):
            values = {f: getattr(line, f) for f in LINE_FIELDS}
            if values["kind"] == "printed" and values["source"] == "file":
                # a file part's numbers stay, as typed ones; a part still waiting for its file has none to keep
                if values["grams"] is None or values["minutes"] is None:
                    continue
                values["source"] = "typed"
            Line.objects.create(frame_size=copy, **values)
        for quote in Quote.objects.filter(frame=frame).only("pk", "settings"):
            if _is_line(quote.settings):
                Quote.objects.filter(pk=quote.pk).update(frame=copy)
        for price in Price.objects.filter(frame=frame).select_related("design"):
            if _is_line(price.design.settings):
                Price.objects.filter(pk=price.pk).update(frame=copy)


def backward(apps, schema_editor):
    Frame = apps.get_model("honeycomb", "FrameSize")
    Quote = apps.get_model("honeycomb", "HoneycombQuote")
    Price = apps.get_model("honeycomb", "HoneycombDesignPrice")
    for copy in Frame.objects.filter(style="line"):
        original = Frame.objects.filter(style="honeycomb", name__iexact=copy.name, shape=copy.shape).first()
        if original is None:
            continue  # a line frame added later has nothing to go back to: it stays (and fails the unique rule)
        Quote.objects.filter(frame=copy).update(frame=original)
        Price.objects.filter(frame=copy).update(frame=original)
        copy.delete()


class Migration(migrations.Migration):
    dependencies = [("honeycomb", "0013_frame_style"), ("catalog", "0020_drop_addon_price")]
    operations = [migrations.RunPython(forward, backward)]
