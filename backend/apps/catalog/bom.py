"""Bills of materials (docs/05 "bom_line"; #318, #319): what a lithophane size or a honeycomb frame needs besides its
own print: bought components x qty, and printed parts (such as the photo frame) costed like a print. Owners are a
`LithophaneSize` or a `honeycomb.FrameSize`; every change is audited."""
import secrets
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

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
    """A component line: unit cost x quantity, rounded to paise."""
    return (line.component.unit_cost * line.qty).quantize(PAISA, rounding=ROUND_HALF_UP)


def printed_line_cost(line, started_at=None) -> Decimal | None:
    """A printed part costed like a print now (`sales.print_cost`: filament, electricity, printer wear on the store
    pricing printer), or None while it has no numbers (waiting for its sliced file). Raises DomainError
    store_not_configured / no_tariff / invalid_setting when it cannot be worked out."""
    from apps.sales.services import print_cost

    if line.grams is None or line.minutes is None:
        return None
    return print_cost(grams=line.grams, minutes=line.minutes, cost_per_kg=line.filament_cost_per_kg,
                      started_at=started_at)["total"]


def costs(owner, started_at=None) -> dict:
    """What goes with every piece of this size or frame, from its list as stored now (never a prefetched copy, which
    a change in this request has made stale): {"frame_print", "components"}. Raises as `printed_line_cost`."""
    rows = list(lines(owner))
    return {"frame_print": printed_cost(owner, rows, started_at), "components": components_cost(owner, rows)}


def printed_cost(owner, rows=None, started_at=None) -> Decimal:
    """The printed parts of one piece added up; a part without numbers counts 0. Raises as `printed_line_cost`."""
    rows = owner.bom_lines.all() if rows is None else rows
    costs = (printed_line_cost(line, started_at) for line in rows if line.kind == BomLine.Kind.PRINTED)
    return sum((c for c in costs if c is not None), Decimal("0.00"))


def components_cost(owner, rows=None) -> Decimal:
    """The bought parts of one piece: unit cost x quantity, each line rounded to paise, added up. Reads
    `owner.bom_lines` (prefetched with their components on the size lists), or the `rows` already loaded."""
    rows = owner.bom_lines.all() if rows is None else rows
    return sum((line_cost(line) for line in rows if line.kind == BomLine.Kind.COMPONENT), Decimal("0.00"))


def _snapshot(line) -> dict:
    row = {"owner": owner_field_of(line), "owner_id": line.lithophane_size_id or line.frame_size_id,
           "kind": line.kind, "sort_order": line.sort_order}
    if line.kind == BomLine.Kind.PRINTED:
        number = lambda v: None if v is None else str(v)  # noqa: E731
        return row | {"name": line.name, "source": line.source, "grams": number(line.grams),
                      "minutes": line.minutes, "filament_cost_per_kg": number(line.filament_cost_per_kg),
                      "sliced_3mf_key": line.sliced_3mf_key, "pending_3mf_key": line.pending_3mf_key}
    return row | {"component": line.component_id, "qty": format(Decimal(line.qty), ".3f")}


def _audit_change(actor, line, before) -> None:
    after = _snapshot(line)
    changed = [k for k in after if after.get(k) != before.get(k)]
    if changed:
        audit.log(actor, "update", TABLE, line.pk, {k: before.get(k) for k in changed},
                  {k: after[k] for k in changed})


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
    reprice_designs([owner])
    return line


def _owned_line(owner, line_id) -> BomLine:
    # lock the line only: the component join is an outer join (it can be null), which PostgreSQL will not lock
    line = BomLine.objects.select_for_update(of=("self",)).select_related("component") \
        .filter(pk=line_id, **{owner_field(owner): owner}).first()
    if line is None:
        raise NotFound("Line not found.")
    return line


PRINT_FIELDS = ("name", "source", "grams", "minutes", "filament_cost_per_kg")


@transaction.atomic
def update_line(*, actor, owner, line_id, sort_order=None, **fields) -> BomLine:
    """Change a line. A component line takes `qty`; a printed part takes the fields of `_change_printed`. Either
    takes `sort_order`. A field the line's kind does not have is a 400."""
    line = _owned_line(owner, line_id)
    before = _snapshot(line)
    allowed = PRINT_FIELDS if line.kind == BomLine.Kind.PRINTED else ("qty",)
    wrong = sorted(k for k in fields if k not in allowed)
    if wrong:
        what = "a printed part" if line.kind == BomLine.Kind.PRINTED else "a component line"
        raise _invalid({k: [f"Not a field of {what}."] for k in wrong})
    if line.kind == BomLine.Kind.PRINTED:
        _change_printed(line, fields)
    elif fields.get("qty") is not None:
        line.qty = _qty(fields["qty"])
    if sort_order is not None:
        line.sort_order = sort_order
    _save_printed(line) if line.kind == BomLine.Kind.PRINTED else line.save()
    _audit_change(actor, line, before)
    reprice_designs([owner])
    return line


@transaction.atomic
def remove_line(*, actor, owner, line_id) -> None:
    line = _owned_line(owner, line_id)
    before = _snapshot(line)
    pk = line.pk
    from apps.core import storage

    storage.delete_after_commit(line.sliced_3mf_key, line.pending_3mf_key)
    line.delete()
    audit.log(actor, "delete", TABLE, pk, before, None)
    reprice_designs([owner])


# ---- printed parts (#319) ------------------------------------------------------------------------------------

PART_FILE_TYPES = ("model/3mf", "application/vnd.ms-package.3dmanufacturing-3dmodel+xml", "application/octet-stream")
MAX_PART_FILE = 50 * 1024 * 1024  # a sliced .3mf with its G-code
MAX_GRAMS = Decimal("100000")
MAX_MINUTES = 100000


def _invalid(fields: dict) -> DomainError:
    return DomainError("validation_error", "Some inputs are not valid", fields, status_code=400)


def _name(value) -> str:
    name = " ".join(str(value or "").split())
    if not name or len(name) > 80:
        raise _invalid({"name": ["A name of 1 to 80 characters, e.g. Front frame."]})
    return name


def _decimal(field, value, *, top, message) -> Decimal:
    try:
        number = None if isinstance(value, bool) else Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        number = None
    if number is None or not number.is_finite() or number < 0 or number > top:
        raise _invalid({field: [message]})
    return number.quantize(PAISA, rounding=ROUND_HALF_UP)


def _grams(value) -> Decimal:
    return _decimal("grams", value, top=MAX_GRAMS, message="Grams of filament, 0 to 100000.")


def _minutes(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) and not (isinstance(value, str) and value.isdigit()):
        raise _invalid({"minutes": ["Whole minutes, 0 to 100000."]})
    minutes = int(value)
    if not 0 <= minutes <= MAX_MINUTES:
        raise _invalid({"minutes": ["Whole minutes, 0 to 100000."]})
    return minutes


def _cost_per_kg(value) -> Decimal | None:
    if value is None or value == "":
        return None
    return _decimal("filament_cost_per_kg", value, top=Decimal("100000"),
                    message="Rupees per kg, 0 to 100000; empty uses the lithophane filament cost.")


def _source(value) -> str:
    if value not in BomLine.Source.values:
        raise _invalid({"source": ["Choose typed (grams and minutes) or file (a sliced .3mf)."]})
    return value


def _name_taken(line) -> bool:
    field = owner_field_of(line)
    return BomLine.objects.filter(**{f"{field}_id": getattr(line, f"{field}_id")}, kind=BomLine.Kind.PRINTED,
                                  name__iexact=line.name).exclude(pk=line.pk).exists()


def _duplicate_name(line) -> DomainError:
    return DomainError("duplicate_part", f"{line.name} is already on this list.",
                       {"name": ["A printed part of this name is already on this list."]}, status_code=400)


def _save_printed(line) -> None:
    if _name_taken(line):
        raise _duplicate_name(line)
    try:
        with transaction.atomic():
            line.save()
    except IntegrityError:
        # named the same at the same moment by someone else (the unique constraint)
        if not _name_taken(line):
            raise
        raise _duplicate_name(line) from None


def _change_printed(line, fields: dict) -> None:
    """Apply a printed part's changes. Typing grams and minutes makes it a typed part (its file is deleted after
    commit); switching to `file` clears the numbers until a sliced file is read."""
    from apps.core import storage

    if "name" in fields:
        line.name = _name(fields["name"])
    if "filament_cost_per_kg" in fields:
        line.filament_cost_per_kg = _cost_per_kg(fields["filament_cost_per_kg"])
    source = _source(fields["source"]) if fields.get("source") is not None else None
    typing = "grams" in fields or "minutes" in fields
    if source == BomLine.Source.FILE and typing:
        raise _invalid({"source": ["Type grams and minutes, or use a sliced file, not both."]})
    if typing or (source == BomLine.Source.TYPED and line.source != BomLine.Source.TYPED):
        grams, minutes = fields.get("grams", line.grams), fields.get("minutes", line.minutes)
        missing = {k: ["Needed for a typed part."] for k, v in (("grams", grams), ("minutes", minutes)) if v is None}
        if missing:
            raise _invalid(missing)
        line.grams, line.minutes = _grams(grams), _minutes(minutes)
        line.source = BomLine.Source.TYPED
        storage.delete_after_commit(line.sliced_3mf_key, line.pending_3mf_key)
        line.sliced_3mf_key = line.pending_3mf_key = ""
    elif source == BomLine.Source.FILE and line.source != BomLine.Source.FILE:
        line.source, line.grams, line.minutes = BomLine.Source.FILE, None, None


@transaction.atomic
def add_printed(*, actor, owner, name, source, grams=None, minutes=None, filament_cost_per_kg=None,
                sort_order=None) -> BomLine:
    """A printed part. A typed part needs grams and minutes; a file part starts without numbers (it counts nothing)
    until its sliced .3mf is uploaded and read (`start_part_file`, `confirm_part_file`)."""
    field = owner_field(owner)
    owner.__class__.objects.select_for_update().filter(pk=owner.pk).first()  # one add at a time per list
    if sort_order is None:
        last = lines(owner).last()
        sort_order = (last.sort_order + 1) if last else 1
    line = BomLine(**{field: owner}, kind=BomLine.Kind.PRINTED, qty=1, name=_name(name),
                   source=_source(source), filament_cost_per_kg=_cost_per_kg(filament_cost_per_kg),
                   sort_order=sort_order)
    if line.source == BomLine.Source.TYPED:
        missing = {k: ["Needed for a typed part."] for k, v in (("grams", grams), ("minutes", minutes)) if v is None}
        if missing:
            raise _invalid(missing)
        line.grams, line.minutes = _grams(grams), _minutes(minutes)
    elif grams is not None or minutes is not None:
        raise _invalid({"source": ["Type grams and minutes, or use a sliced file, not both."]})
    _save_printed(line)
    audit.log(actor, "create", TABLE, line.pk, None, _snapshot(line))
    reprice_designs([owner])
    return line


def _printed_line(owner, line_id) -> BomLine:
    line = _owned_line(owner, line_id)
    if line.kind != BomLine.Kind.PRINTED:
        raise DomainError("not_a_printed_part", "Only a printed part takes a sliced file.", {}, status_code=400)
    return line


@transaction.atomic
def start_part_file(*, actor, owner, line_id, content_type) -> str:
    """Step 1 of a sliced .3mf for a printed part: a fresh pending key and a signed link to PUT the file to. The
    numbers stay as they are until `confirm_part_file` reads the new file. Returns the upload link."""
    from apps.core import storage

    if content_type not in PART_FILE_TYPES:
        raise _invalid({"content_type": [f"Must be one of {', '.join(PART_FILE_TYPES)}."]})
    line = _printed_line(owner, line_id)
    before = _snapshot(line)
    storage.delete_after_commit(line.pending_3mf_key)
    line.pending_3mf_key = f"catalog/bom/{line.pk}/{secrets.token_hex(8)}.3mf"
    line.save(update_fields=["pending_3mf_key", "updated_at"])
    _audit_change(actor, line, before)
    return storage.upload_url(line.pending_3mf_key, content_type)


@transaction.atomic
def confirm_part_file(*, actor, owner, line_id) -> BomLine:
    """Step 2: read the uploaded file's slicer estimate (every plate and filament added up) into the part's grams
    and minutes; the part becomes a file part and the old file is deleted after commit. 409 no_pending_file
    without step 1, 409 file_missing while the file has not arrived, 400 file_too_large over 50 MB, 400
    no_estimate for a file without a slicer estimate (not sliced, or broken), 400 estimate_out_of_range over
    100000 g or minutes; a refused file is deleted and the numbers stay as they were."""
    from apps.core import storage
    from apps.production.slice_totals import read_totals

    line = _printed_line(owner, line_id)
    key = line.pending_3mf_key
    if not key:
        raise DomainError("no_pending_file", "Ask for an upload link first.", {})
    if not storage.exists(key):
        raise DomainError("file_missing", "The sliced file has not arrived; upload it again.", {})
    data = storage.read_head(key, MAX_PART_FILE + 1)
    if len(data) > MAX_PART_FILE:
        storage.delete(key)
        raise DomainError("file_too_large", "The sliced file is larger than 50 MB.", {}, status_code=400)
    totals = read_totals(data)
    if totals is None:
        storage.delete(key)
        raise DomainError("no_estimate", "This file has no slicer estimate. Slice the part in Bambu Studio or "
                          "OrcaSlicer and export the sliced file (File > Export > Export plate sliced file).", {},
                          status_code=400)
    minutes, grams = totals
    if grams > MAX_GRAMS or minutes > MAX_MINUTES:
        storage.delete(key)
        raise DomainError("estimate_out_of_range", "This file adds up to more than 100000 g or 100000 minutes; "
                          "slice the part on its own.", {}, status_code=400)
    before = _snapshot(line)
    storage.delete_after_commit(line.sliced_3mf_key)
    line.sliced_3mf_key, line.pending_3mf_key = key, ""
    line.source, line.grams, line.minutes = BomLine.Source.FILE, _grams(grams), minutes
    line.save()
    _audit_change(actor, line, before)
    reprice_designs([owner])
    return line


# ---- re-pricing ready-made designs after a change (#320) -----------------------------------------------------

def owners_using(component) -> list:
    """Every lithophane size and honeycomb frame whose bill of materials holds this component."""
    rows = BomLine.objects.filter(component=component).select_related("lithophane_size", "frame_size")
    return [line.lithophane_size or line.frame_size for line in rows]  # a component is on a list at most once


def reprice_designs(owners) -> int:
    """Work the suggested prices of ready-made designs out again after these sizes' or frames' bills of materials
    (or a component on them) changed, from the grams and minutes they were sliced at: a lithophane design's ready
    slices, a honeycomb design's priced staff quotes. The Owner's own prices and customers' quotes are left as they
    are. When the store cannot price (no pricing printer or tariff), the old prices stay. Returns how many changed."""
    from apps.honeycomb.models import HoneycombQuote
    from apps.sales.services import quote_price, steps_snapshot

    from .models import DesignSlice

    changed = 0
    for owner in owners:
        try:
            parts = costs(owner)  # once per size or frame, from the list as it is now
        except DomainError:
            return changed  # the store cannot price now: every old price stays
        if isinstance(owner, LithophaneSize):
            rows = DesignSlice.objects.select_for_update().filter(
                size=owner, status=DesignSlice.Status.READY, grams__isnull=False, minutes__isnull=False)
            grams, minutes, field = "grams", "minutes", "suggested_price"
        else:
            rows = HoneycombQuote.objects.select_for_update().filter(
                frame=owner, design__isnull=False, is_test=True, status=HoneycombQuote.Status.PRICED,
                final_grams__isnull=False, final_minutes__isnull=False)
            grams, minutes, field = "final_grams", "final_minutes", "final_price"
        for row in rows:
            try:
                steps = quote_price(grams=getattr(row, grams), minutes=getattr(row, minutes), part_costs=parts)
            except DomainError:
                return changed  # the store cannot price now: every old price stays
            price, snapshot = steps["suggested_price"], steps_snapshot(steps)
            # the steps are saved even when rounding keeps the price: the order page shows what it is made of
            if price != getattr(row, field) or snapshot != (row.price_steps or {}):
                if price != getattr(row, field):
                    changed += 1
                setattr(row, field, price)
                row.price_steps = snapshot
                row.save(update_fields=[field, "price_steps", "updated_at"])
    return changed
