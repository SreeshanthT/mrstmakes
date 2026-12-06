"""#318: today's single add-on price becomes a bill-of-materials line, so it keeps counting once prices are taken
from the bill of materials (#320). Each lithophane size and honeycomb frame with an add-on price gets a component
named after its add-on (or "Add-on") at that price, and a line x 1. An equal name at an equal price shares one
component; the same name at another price gets the size's name added. The reverse removes the lines only."""
from decimal import Decimal

from django.db import migrations


NOTE = "From the add-on price before bills of materials (#318)"


def _fits(row, price) -> bool:
    """A component that can stand for this add-on: an active piece at the same price."""
    return row is not None and row.active and row.unit == "pc" and row.unit_cost == price


def _component(Component, name, price, owner_name):
    """The component for one add-on: one already there with this name (any case) when it fits, else a new one,
    named after the add-on or, when that name is taken, the add-on and the size, numbered if need be."""
    base = f"{name} ({owner_name})"[:110]
    for candidate in [name[:120], base] + [f"{base} {n}" for n in range(2, 1000)]:
        same = Component.objects.filter(name__iexact=candidate).first()
        if _fits(same, price):
            return same
        if same is None:
            return Component.objects.create(name=candidate, unit="pc", unit_cost=price, notes=NOTE)
    raise RuntimeError(f"No free component name for the add-on {name!r}")


def forward(apps, schema_editor):
    Component = apps.get_model("catalog", "Component")
    BomLine = apps.get_model("catalog", "BomLine")
    owners = [(size, "lithophane_size") for size in apps.get_model("catalog", "LithophaneSize").objects.all()]
    owners += [(frame, "frame_size") for frame in apps.get_model("honeycomb", "FrameSize").objects.all()]
    for owner, field in owners:
        if owner.addon_price <= Decimal(0):
            continue
        name = " ".join((owner.addon_name or "").split()) or "Add-on"
        component = _component(Component, name[:120], owner.addon_price, owner.name)
        if not BomLine.objects.filter(**{field: owner}, component=component).exists():
            BomLine.objects.create(**{field: owner}, kind="component", component=component, qty=Decimal(1))


def backward(apps, schema_editor):
    apps.get_model("catalog", "BomLine").objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [("catalog", "0017_bom"), ("honeycomb", "0010_white_filament")]

    operations = [migrations.RunPython(forward, backward)]
