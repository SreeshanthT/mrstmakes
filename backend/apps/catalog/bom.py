"""Bills of materials (docs/05 "bom_line"; #318): what a lithophane size or a honeycomb frame needs besides its own
print. Owners are a `LithophaneSize` or a `honeycomb.FrameSize`; every change is audited."""
from decimal import ROUND_HALF_UP, Decimal

from django.db import IntegrityError, transaction
from rest_framework.exceptions import NotFound

from apps.core import audit
from apps.core.exceptions import DomainError

from .models import BomLine, Component, LithophaneSize

TABLE = "catalog_bomline"
PAISA = Decimal("0.01")


def owner_field(owner) -> str:
    return "lithophane_size" if isinstance(owner, LithophaneSize) else "frame_size"


def lines(owner):
    return BomLine.objects.filter(**{owner_field(owner): owner}).select_related("component").order_by("sort_order",
                                                                                                       "id")


def line_cost(line) -> Decimal:
    return (line.component.unit_cost * line.qty).quantize(PAISA, rounding=ROUND_HALF_UP)


def components_cost(owner, rows=None) -> Decimal:
    """The bought parts of one piece: unit cost x quantity, each line rounded to paise, added up. Reads
    `owner.bom_lines` (prefetched with their components on the size lists), or the `rows` already loaded."""
    rows = owner.bom_lines.all() if rows is None else rows
    return sum((line_cost(line) for line in rows if line.kind == BomLine.Kind.COMPONENT), Decimal("0.00"))


def _snapshot(line) -> dict:
    return {"owner": owner_field_of(line), "owner_id": line.lithophane_size_id or line.frame_size_id,
            "kind": line.kind, "component": line.component_id, "qty": format(Decimal(line.qty), ".3f"),
            "sort_order": line.sort_order}


def owner_field_of(line) -> str:
    return "lithophane_size" if line.lithophane_size_id else "frame_size"


def _qty(value) -> Decimal:
    try:
        qty = Decimal(str(value))
    except Exception:
        qty = None
    if qty is None or not qty.is_finite() or qty <= 0 or qty.adjusted() > 6 or qty != qty.quantize(Decimal("0.001")):
        raise DomainError("validation_error", "Some inputs are not valid",
                          {"qty": ["A quantity above 0, with at most 3 decimal places."]}, status_code=400)
    return qty


def _duplicate(component) -> DomainError:
    return DomainError("duplicate_component", f"{component.name} is already on this list; change its quantity.",
                       {"component": ["Already on this list."]}, status_code=400)


@transaction.atomic
def add_line(*, actor, owner, component_id, qty, sort_order=None) -> BomLine:
    component = Component.objects.select_for_update().filter(pk=component_id).first()
    if component is None or not component.active:
        raise DomainError("validation_error", "Some inputs are not valid",
                          {"component": ["Choose an active component."]}, status_code=400)
    field = owner_field(owner)
    if BomLine.objects.filter(**{field: owner}, component=component).exists():
        raise _duplicate(component)
    if sort_order is None:
        last = lines(owner).last()
        sort_order = (last.sort_order + 1) if last else 1
    line = BomLine(**{field: owner}, kind=BomLine.Kind.COMPONENT, component=component, qty=_qty(qty),
                   sort_order=sort_order)
    try:
        with transaction.atomic():
            line.save()
    except IntegrityError:
        # added at the same moment by someone else (the unique constraint), whatever the database calls it
        if not BomLine.objects.filter(**{field: owner}, component=component).exists():
            raise
        raise _duplicate(component) from None
    audit.log(actor, "create", TABLE, line.pk, None, _snapshot(line))
    return line


def _owned_line(owner, line_id) -> BomLine:
    # lock the line only: the component join is an outer join (it can be null), which PostgreSQL will not lock
    line = BomLine.objects.select_for_update(of=("self",)).select_related("component") \
        .filter(pk=line_id, **{owner_field(owner): owner}).first()
    if line is None:
        raise NotFound("Line not found.")
    return line


@transaction.atomic
def update_line(*, actor, owner, line_id, qty=None, sort_order=None) -> BomLine:
    line = _owned_line(owner, line_id)
    before = _snapshot(line)
    if qty is not None:
        line.qty = _qty(qty)
    if sort_order is not None:
        line.sort_order = sort_order
    line.save()
    after = _snapshot(line)
    changed = [k for k in after if after[k] != before[k]]
    if changed:
        audit.log(actor, "update", TABLE, line.pk, {k: before[k] for k in changed}, {k: after[k] for k in changed})
    return line


@transaction.atomic
def remove_line(*, actor, owner, line_id) -> None:
    line = _owned_line(owner, line_id)
    before = _snapshot(line)
    pk = line.pk
    line.delete()
    audit.log(actor, "delete", TABLE, pk, before, None)
