"""Catalog rules that are more than plain edits."""
import unicodedata
from decimal import Decimal

from django.db import IntegrityError, transaction
from rest_framework.exceptions import NotFound

from apps.core import audit
from apps.core.exceptions import DomainError

from .models import Component, LithophaneSize, PartAlias, Product, ProductPart

CONNECTION_FIELDS = ("connection", "host", "serial_no")


def connection_snapshot(printer) -> dict:
    """What the audit log keeps about a printer's LAN connection: never the access code itself."""
    return {**{f: getattr(printer, f) for f in CONNECTION_FIELDS}, "access_code_set": bool(printer.access_code_enc)}


def audit_connection_change(*, actor, printer, before: dict | None):
    """One audit row when a printer's connection, host, serial or access code changed (or on create
    with a connection). The code is recorded only as set or not set, plus whether it was replaced."""
    after = connection_snapshot(printer)
    code_replaced = before is not None and before.get("_code") != printer.access_code_enc and after["access_code_set"]
    old = {k: v for k, v in (before or {}).items() if not k.startswith("_")}
    changed = [k for k in after if old.get(k) != after[k]]
    if not changed and not code_replaced:
        return
    if before is None and after["connection"] == "none" and not after["access_code_set"]:
        return  # a new printer without a connection: nothing to record
    audit.log(actor, "update" if before is not None else "create", "catalog_printer", printer.pk,
              {k: old.get(k) for k in changed},
              {**{k: after[k] for k in changed}, "access_code_replaced": code_replaced, "what": "connection"})


def product_snapshot(product) -> dict:
    from django.core.serializers.json import DjangoJSONEncoder
    from django.forms.models import model_to_dict
    import json

    fields = [f.name for f in Product._meta.concrete_fields if f.editable and f.name not in ("id",)]
    return json.loads(json.dumps(model_to_dict(product, fields=fields), cls=DjangoJSONEncoder))


def audit_product_change(*, actor, product, before: dict | None):
    """An audit row for a product created or changed through the API, with the changed fields only."""
    after = product_snapshot(product)
    if before is None:
        audit.log(actor, "create", "catalog_product", product.pk, None, after)
        return
    changed = [k for k in after if before.get(k) != after[k]]
    if changed:
        audit.log(actor, "update", "catalog_product", product.pk, {k: before.get(k) for k in changed},
                  {k: after[k] for k in changed})


# --- product parts (docs/04 "Products and parts") -------------------------------------------------

PART_FIELDS = ("name", "qty_per_product", "weight_g", "active")


def _part_snapshot(part) -> dict:
    return {f: format(Decimal(getattr(part, f)), ".2f") if f == "weight_g" else getattr(part, f) for f in PART_FIELDS}


def _clean_name(value: str, field: str) -> str:
    value = " ".join(unicodedata.normalize("NFC", value or "").split())
    if not value:
        raise DomainError("validation_error", "Some inputs are not valid", {field: ["This field may not be blank."]},
                          status_code=400)
    return value


def _locked_product(product_id):
    product = Product.objects.select_for_update().filter(pk=product_id, deleted_at__isnull=True).first()
    if product is None:
        raise NotFound("Product not found.")
    return product


def _check_name_free(product, name, exclude_pk=None):
    clash = ProductPart.objects.filter(product=product, name__iexact=name).exclude(pk=exclude_pk)
    if clash.exists():
        raise DomainError("duplicate_name", f"{product.sku} already has a part called {name}.",
                          {"name": ["A part with this name already exists (any case)."]}, status_code=400)


@transaction.atomic
def create_part(*, actor, product_id, name, qty_per_product, weight_g=0, active=True):
    product = _locked_product(product_id)
    if product.tracking_level == Product.Tracking.UNIT:
        raise DomainError("parts_not_allowed", "Unit-tracked products (lithophane) cannot have parts.",
                          status_code=400)
    name = _clean_name(name, "name")
    _check_name_free(product, name)
    part = ProductPart.objects.create(product=product, name=name, qty_per_product=qty_per_product,
                                      weight_g=weight_g, active=active)
    audit.log(actor, "create", "catalog_productpart", part.pk, None, _part_snapshot(part))
    return part


@transaction.atomic
def update_part(*, actor, part_id, **changes):
    part = ProductPart.objects.select_related("product").filter(pk=part_id).first()
    if part is None:
        raise NotFound("Part not found.")
    _locked_product(part.product_id)
    part = ProductPart.objects.select_for_update().get(pk=part_id)
    before = _part_snapshot(part)
    if "name" in changes:
        changes["name"] = _clean_name(changes["name"], "name")
        _check_name_free(part.product, changes["name"], exclude_pk=part.pk)
    for field, value in changes.items():
        if field in PART_FIELDS:
            setattr(part, field, value)
    part.save()
    after = _part_snapshot(part)
    changed = [k for k in after if after[k] != before[k]]
    if changed:
        audit.log(actor, "update", "catalog_productpart", part.pk,
                  {k: before[k] for k in changed}, {k: after[k] for k in changed})
    return part


@transaction.atomic
def add_alias(*, actor, part_id, alias):
    part = ProductPart.objects.filter(pk=part_id).first()
    if part is None:
        raise NotFound("Part not found.")
    product = _locked_product(part.product_id)
    if not part.active:
        raise DomainError("part_inactive", f"{part.name} is no longer used; activate it first.", status_code=400)
    alias = _clean_name(alias, "alias")
    existing = PartAlias.objects.filter(product=product, alias__iexact=alias).select_related("part").first()
    if existing is not None:
        if existing.part_id == part.pk:
            return existing  # already remembered for this part
        raise DomainError("duplicate_alias", f"{alias} already means {existing.part.name} on {product.sku}.",
                          {"alias": ["This name already belongs to another part of the product."]}, status_code=400)
    row = PartAlias.objects.create(part=part, product=product, alias=alias)
    audit.log(actor, "create", "catalog_partalias", row.pk, None, {"part": part.pk, "alias": alias})
    return row


@transaction.atomic
def remove_alias(*, actor, alias_id):
    row = PartAlias.objects.select_for_update().filter(pk=alias_id).first()
    if row is None:
        raise NotFound("Alias not found.")
    audit.log(actor, "delete", "catalog_partalias", row.pk, {"part": row.part_id, "alias": row.alias}, None)
    row.delete()


def remember_alias(*, actor, part, object_name):
    """Remember an object name for `part` (a person picked it on a run), without its file extension.
    The copy suffix is kept (Part_1 and Part_2 may be different parts); later copies still match through
    the alias's base name, unless two aliases with that base name mean different parts."""
    from .matching import without_extension

    return add_alias(actor=actor, part_id=part.pk, alias=without_extension(object_name))


# ---- lithophane sizes (docs/05 "lithophane_size") ---------------------------------------------------------

SIZE_FIELDS = ("name", "width_mm", "height_mm", "min_thickness_mm", "max_thickness_mm", "border_mm", "addon_name",
               "product", "active", "sort_order", "process_profile", "filament_profile")
SIZE_FKS = ("product", "process_profile", "filament_profile")


def _size_snapshot(size) -> dict:
    out = {}
    for f in SIZE_FIELDS + ("orientation",):
        value = getattr(size, f"{f}_id" if f in SIZE_FKS else f)
        field = LithophaneSize._meta.get_field(f)
        if field.get_internal_type() == "DecimalField":  # as stored, whatever was typed ("250" is "250.0")
            value = format(Decimal(value), f".{field.decimal_places}f")
        out[f] = value
    return out


def _check_size(size, check_product=True) -> None:
    """The size's rules as 400s with the field named, before the database constraints would refuse it."""
    errors = {}
    if not (0 < size.width_mm <= 256):
        errors["width_mm"] = ["Between 0 and 256 mm (the printer's build volume)."]
    if not (0 < size.height_mm <= 256):
        errors["height_mm"] = ["Between 0 and 256 mm (the printer's build volume)."]
    from apps.production.models import SlicerProfile

    for field, kind in (("process_profile", "process"), ("filament_profile", "filament")):
        pk = getattr(size, f"{field}_id")
        # read under a lock (create_size and update_size are atomic), so a profile made inactive at the same
        # moment cannot be chosen (production.profiles.edit_profile locks it too)
        profile = SlicerProfile.objects.select_for_update().filter(pk=pk).first() if pk else None
        if pk and (profile is None or profile.kind != kind or not profile.active):
            errors[field] = [f"Choose an active {kind} profile, or none for the lithophane default."]
    if not size.min_thickness_mm > 0:
        errors["min_thickness_mm"] = ["Must be more than 0."]
    if not size.max_thickness_mm > size.min_thickness_mm:
        errors["max_thickness_mm"] = ["Must be more than the minimum thickness."]
    if size.border_mm < 0:
        errors["border_mm"] = ["Cannot be negative."]
    elif "width_mm" not in errors and "height_mm" not in errors \
            and 2 * size.border_mm >= min(size.width_mm, size.height_mm):
        errors["border_mm"] = ["The border must leave room for the picture."]
    product = size.product
    if check_product and (product.deleted_at is not None or not (product.category == Product.Category.LITHOPHANE
                                                                 and product.tracking_level == Product.Tracking.UNIT)):
        errors["product"] = ["Choose a unit-tracked lithophane product."]
    if errors:
        raise DomainError("validation_error", "Some inputs are not valid", errors, status_code=400)
    if LithophaneSize.objects.filter(name__iexact=size.name).exclude(pk=size.pk).exists():
        raise DomainError("duplicate_name", f"A size called {size.name} already exists.",
                          {"name": ["A size with this name already exists (any case)."]}, status_code=400)


def _tidy(size) -> None:
    size.name = _clean_name(size.name, "name")
    size.addon_name = " ".join((size.addon_name or "").split())


def _save_size(size) -> None:
    """Save, turning a name taken at the same moment (the case-insensitive unique index) into the 400."""
    try:
        with transaction.atomic():
            size.save()
    except IntegrityError as exc:
        if "lithophane_size_name_unique" not in str(exc):
            raise
        raise DomainError("duplicate_name", f"A size called {size.name} already exists.",
                          {"name": ["A size with this name already exists (any case)."]}, status_code=400) from None


@transaction.atomic
def create_size(*, actor, **values) -> LithophaneSize:
    size = LithophaneSize(**{k: v for k, v in values.items() if k in SIZE_FIELDS})
    _tidy(size)
    _check_size(size)
    _save_size(size)
    audit.log(actor, "create", "catalog_lithophanesize", size.pk, None, _size_snapshot(size))
    return size


@transaction.atomic
def update_size(*, actor, size_id, **changes) -> LithophaneSize:
    size = LithophaneSize.objects.select_for_update().select_related("product").filter(pk=size_id).first()
    if size is None:
        raise NotFound("Size not found.")
    before = _size_snapshot(size)
    product_before = size.product_id
    for field, value in changes.items():
        if field in SIZE_FIELDS:
            setattr(size, field, value)
    _tidy(size)
    # the product is checked when it is chosen, so a size can still be deactivated if its product changed
    _check_size(size, check_product=size.product_id != product_before)
    _save_size(size)
    after = _size_snapshot(size)
    if any(after[f] != before[f] for f in ("width_mm", "height_mm", "border_mm", "min_thickness_mm",
                                           "max_thickness_mm")):
        _unlink_slice_stock(actor, size=size, why="new size")  # pieces printed before are not what it makes now
    changed = [k for k in after if after[k] != before[k]]
    if changed:
        audit.log(actor, "update", "catalog_lithophanesize", size.pk,
                  {k: before[k] for k in changed}, {k: after[k] for k in changed})
    return size


# ---- ready-made designs (docs/06 "POST /products/{id}/design-image/") ----------------------------------------

DESIGN_IMAGE_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


def _design_image_audit(actor, product, before: dict, reason: str) -> None:
    after = {"design_image_key": product.design_image_key, "design_image_pending_key": product.design_image_pending_key}
    audit.log(actor, "update", "catalog_product", product.pk, before, {**after, "reason": reason})


def _image_keys(product) -> dict:
    return {"design_image_key": product.design_image_key, "design_image_pending_key": product.design_image_pending_key}


@transaction.atomic
def start_design_image(*, actor, product_id, content_type) -> tuple:
    """Step 1 of new artwork: a fresh key held as pending and a signed link to PUT the file to. The image shown
    now stays until confirm_design_image finds the new file (a PUT that never happens loses nothing). A pending
    upload from before is dropped. Returns (product, upload link)."""
    import secrets

    from apps.core import storage

    if content_type not in DESIGN_IMAGE_TYPES:
        raise DomainError("validation_error", "Unsupported image type.",
                          {"content_type": [f"Must be one of {', '.join(sorted(DESIGN_IMAGE_TYPES))}."]},
                          status_code=400)
    product = _locked_product(product_id)
    if not product.is_design:
        raise DomainError("not_a_design", "Mark the product as a ready-made design first.", {"is_design": False})
    before = _image_keys(product)
    storage.delete_after_commit(product.design_image_pending_key)
    product.design_image_pending_key = (f"catalog/designs/{product.pk}/{secrets.token_hex(8)}."
                                        f"{DESIGN_IMAGE_TYPES[content_type]}")
    product.save(update_fields=["design_image_pending_key", "updated_at"])
    _design_image_audit(actor, product, before, "upload started")
    return product, storage.upload_url(product.design_image_pending_key, content_type)


@transaction.atomic
def confirm_design_image(*, actor, product_id):
    """Step 2: the uploaded file becomes the design's image and the old one is deleted after commit.
    409 no_pending_image without step 1, 409 image_missing while the file has not arrived."""
    from apps.core import storage

    product = _locked_product(product_id)
    if not product.design_image_pending_key:
        raise DomainError("no_pending_image", "Ask for an upload link first.", {})
    if not storage.exists(product.design_image_pending_key):
        raise DomainError("image_missing", "The new artwork has not arrived; upload it again.", {})
    before = _image_keys(product)
    storage.delete_after_commit(product.design_image_key)
    product.design_image_key, product.design_image_pending_key = product.design_image_pending_key, ""
    product.save(update_fields=["design_image_key", "design_image_pending_key", "updated_at"])
    _design_image_audit(actor, product, before, "replaced" if before["design_image_key"] else "added")
    _unlink_slice_stock(actor, design=product, why="new artwork")
    _reslice_after_new_artwork(product)
    return product


def drop_design_image(*, actor, product) -> None:
    """A product that stops being a design keeps no artwork (called after the edit is saved, same transaction)."""
    from apps.core import storage

    if not (product.design_image_key or product.design_image_pending_key):
        return
    before = _image_keys(product)
    storage.delete_after_commit(product.design_image_key, product.design_image_pending_key)
    product.design_image_key = product.design_image_pending_key = ""
    product.save(update_fields=["design_image_key", "design_image_pending_key", "updated_at"])
    _design_image_audit(actor, product, before, "no longer a design")


# ---- creating and listing designs (docs/06 "GET, POST /products/designs/") ----------------------------------

DESIGN_SKU_PREFIX = "DSN-"


def _next_design_sku() -> str:
    """The next free DSN-0001, DSN-0002, ... (deleted products keep their SKU, so they are counted too)."""
    import re

    numbers = [int(m.group(1)) for sku in Product.objects.filter(sku__startswith=DESIGN_SKU_PREFIX)
               .values_list("sku", flat=True) if (m := re.fullmatch(r"DSN-(\d+)", sku))]
    return f"{DESIGN_SKU_PREFIX}{max(numbers, default=0) + 1:04d}"


def create_design(*, actor, name, store_description="", retries=5):
    """A new ready-made lithophane design: the unit-tracked lithophane product behind it, with its own SKU.
    The artwork, slices and prices follow on the product (start_design_image, start_design_slices)."""
    name = _clean_name(name, "name")
    for attempt in range(retries):
        try:
            with transaction.atomic():
                product = Product.objects.create(
                    sku=_next_design_sku(), name=name, category=Product.Category.LITHOPHANE,
                    tracking_level=Product.Tracking.UNIT, is_design=True,
                    store_description=" ".join((store_description or "").split()))
                audit_product_change(actor=actor, product=product, before=None)
                return product
        except IntegrityError:  # another design took the same SKU at the same moment
            if attempt == retries - 1:
                raise
    raise AssertionError("unreachable")


def store_order() -> list:
    """The store's order for designs: positions 1, 2, … first, then those without one (0), each by name."""
    from django.db.models import Case, IntegerField, Value, When

    unplaced = Case(When(store_sort=0, then=Value(1)), default=Value(0), output_field=IntegerField())
    return [unplaced, "store_sort", "name", "id"]


def design_rows():
    """The designs (not deleted) by store position, then name, each with `ready_sizes` (ready at an active size)
    and `from_price` (the lowest of those prices: the override, else the suggestion)."""
    from django.db.models import Count, Min, Q
    from django.db.models.functions import Coalesce

    from .models import DesignSlice

    ready = Q(design_slices__status=DesignSlice.Status.READY, design_slices__size__active=True)
    return (Product.objects.filter(is_design=True, deleted_at__isnull=True).prefetch_related("images")
            .annotate(ready_sizes=Count("design_slices", filter=ready),
                      from_price=Min(Coalesce("design_slices__price_override", "design_slices__suggested_price"),
                                     filter=ready))
            .order_by(*store_order()))


# ---- design slices (docs/06 "POST /products/{id}/slice-design/") ---------------------------------------------

@transaction.atomic
def start_design_slices(*, actor, product_id) -> list:
    """Slice the design's artwork at every active size, on the slicer worker. A size sliced before is sliced
    again (its price override is kept). Returns the slices of the active sizes."""
    from .models import DesignSlice

    product = _locked_product(product_id)
    if not product.is_design:
        raise DomainError("not_a_design", "Mark the product as a ready-made design first.", {"is_design": False})
    if not product.design_image_key:
        raise DomainError("design_image_missing", "Upload the design's artwork first.", {})
    sizes = list(LithophaneSize.objects.filter(active=True).order_by("sort_order", "id"))
    if not sizes:
        raise DomainError("no_active_sizes", "There is no active lithophane size to slice for.", {})
    slices = _queue_slices(product, sizes)
    audit.log(actor, "update", "catalog_product", product.pk, {},
              {"design_slices": "started", "sizes": [s.size_id for s in slices]})
    return slices


def _queue_slices(product, sizes) -> list:
    """Reset each size's slice to `slicing` under a new request number and queue it after commit. A run of an
    earlier request that is still going drops its result when it sees the number moved on."""
    from .models import DesignSlice

    slices = []
    for size in sizes:
        row, _ = DesignSlice.objects.select_for_update().get_or_create(product=product, size=size)
        row.status, row.failure_reason, row.slice_started_at = DesignSlice.Status.SLICING, "", None
        row.slice_request += 1
        row.save(update_fields=["status", "failure_reason", "slice_started_at", "slice_request", "updated_at"])
        slices.append(row)
    jobs = [(row.pk, row.slice_request) for row in slices]

    def queue():
        from apps.store.tasks import slice_design

        for slice_id, request in jobs:
            slice_design.delay(slice_id, request)
    transaction.on_commit(queue)
    return slices


def _reslice_after_new_artwork(product) -> None:
    """New artwork: every slice made from the old one is redone at its size (inactive sizes fail with the reason),
    so no price or print file belongs to a picture the design no longer shows."""
    from .models import DesignSlice

    rows = list(DesignSlice.objects.select_for_update().select_related("size").filter(product=product))
    active = [r.size for r in rows if r.size.active]
    if active:
        _queue_slices(product, active)
    for row in rows:
        if not row.size.active:
            row.status, row.failure_reason = DesignSlice.Status.FAILED, "The artwork changed; this size is not on sale."
            row.slice_request += 1  # a run of the old artwork must not save over this
            row.save(update_fields=["status", "failure_reason", "slice_request", "updated_at"])


# ---- ready-made lithophane designs in stock (#362) ------------------------------------------------------------

def _unlink_slice_stock(actor, *, design=None, size=None, why: str) -> None:
    """The pieces printed ahead no longer match (new artwork, or a size of another shape): unlink them; their
    products keep their stock. Make stock product makes fresh ones."""
    from .models import DesignSlice

    rows = DesignSlice.objects.select_for_update().filter(stock_product__isnull=False)
    rows = rows.filter(product=design) if design is not None else rows.filter(size=size)
    for row in rows:
        audit.log(actor, "update", "catalog_designslice", row.pk, {"stock_product": row.stock_product_id},
                  {"stock_product": None, "why": why})
        row.stock_product = None
        row.save(update_fields=["stock_product", "updated_at"])


@transaction.atomic
def make_slice_stock(*, actor, product_id, slice_id):
    """The design at one size as a batch-tracked product, to print ahead and sell from stock (#362): "<design> –
    <size>", category lithophane, with the slice's grams and minutes, linked to the slice. Made once: a linked slice
    answers its product. 400 unless the slice is ready at an active size."""
    from .models import DesignSlice

    design = _locked_product(product_id)
    row = (DesignSlice.objects.select_for_update(of=("self",)).select_related("size")
           .filter(pk=slice_id, product=design).first())
    if row is None:
        raise NotFound("Design slice not found.")
    if row.stock_product_id:
        return row.stock_product
    if not design.is_design or row.status != DesignSlice.Status.READY or not row.size.active:
        raise DomainError("validation_error", "Some inputs are not valid",
                          {"slice": ["Slice the design at this size first."]}, status_code=400)
    base = sku = f"{design.sku[:28]}-{row.size_id}"  # room for the size and a -n within the 40 characters
    n = 1
    while Product.objects.filter(sku=sku).exists():  # made before and unlinked since: a fresh one
        n += 1
        sku = f"{base}-{n}"
    product = Product.objects.create(
        sku=sku, name=f"{design.name} – {row.size.name}"[:160], category=Product.Category.LITHOPHANE,
        tracking_level=Product.Tracking.BATCH, units_per_plate=1, weight_g=row.grams or 0,
        print_minutes=row.minutes or 0,
        specs=[{"label": "Design", "value": design.name[:80]}, {"label": "Size", "value": row.size.name[:80]}],
        store_description=design.store_description[:1000])
    audit.log(actor, "create", "catalog_product", product.pk, None,
              {"sku": product.sku, "name": product.name, "made_for_design": design.pk, "size": row.size_id})
    row.stock_product = product
    row.save(update_fields=["stock_product", "updated_at"])
    audit.log(actor, "update", "catalog_designslice", row.pk, {"stock_product": None}, {"stock_product": product.pk})
    return product


def slice_stock_offer(product, *, lock=False):
    """A lithophane design's stock product as the cart sells it: {price, name, image_key, link} while the product
    is active and the design is on sale and ready at that size (the design's own price), else None (#362). `lock`
    (checkout): only the slice is locked, after its product (checkout locks products in id order and each has one
    slice), never the design: the design's editors lock the design first, so locking it here could deadlock."""
    from .models import DesignSlice

    if not product.active or product.deleted_at is not None:
        return None
    row = DesignSlice.objects.filter(stock_product=product).only("pk", "product_id").first()
    if row is None:
        return None
    if lock:
        row = DesignSlice.objects.select_for_update().filter(pk=row.pk, stock_product=product).first()
        if row is None:  # unlinked meanwhile
            return None
    design = Product.objects.filter(pk=row.product_id).first()
    row = DesignSlice.objects.select_related("size").get(pk=row.pk)
    on_sale = (design.is_design and design.store_published and design.active and design.deleted_at is None
               and design.design_image_key)
    if not on_sale or row.status != DesignSlice.Status.READY or not row.size.active or row.price is None:
        return None
    return {"price": row.price, "name": product.name, "image_key": design.design_image_key,
            "link": f"/designs/lithophane?d={design.pk}"}


@transaction.atomic
def set_design_price(*, actor, product_id, slice_id, price_override):
    """The Owner's own price for a design at one size; None goes back to the suggested price."""
    from .models import DesignSlice

    row = DesignSlice.objects.select_for_update().filter(pk=slice_id, product_id=product_id).first()
    if row is None:
        raise NotFound("Design slice not found.")
    before = {"price_override": str(row.price_override) if row.price_override is not None else None}
    row.price_override = price_override
    row.save(update_fields=["price_override", "updated_at"])
    audit.log(actor, "update", "catalog_designslice", row.pk, before,
              {"price_override": str(price_override) if price_override is not None else None})
    return row


# ---- components: bought parts and their cost (docs/05 "component"; #317) ---------------------------------------

COMPONENT_FIELDS = ("name", "unit", "unit_cost", "notes", "active")
DUPLICATE_COMPONENT = {"name": ["A component with this name already exists (any case)."]}


def _component_snapshot(row) -> dict:
    return {f: format(Decimal(row.unit_cost), ".2f") if f == "unit_cost" else getattr(row, f) for f in COMPONENT_FIELDS}


def _save_component(row) -> None:
    """Check and save, turning a name taken at the same moment (the case-insensitive unique index) into the 400."""
    row.name = _clean_name(row.name, "name")
    row.notes = " ".join((row.notes or "").split())
    errors = {}
    if row.unit not in Component.Unit.values:
        errors["unit"] = [f"One of: {', '.join(Component.Unit.values)}."]
    if row.unit_cost is None or row.unit_cost < 0:
        errors["unit_cost"] = ["A cost of 0 or more is required."]
    if errors:
        raise DomainError("validation_error", "Some inputs are not valid", errors, status_code=400)
    if Component.objects.filter(name__iexact=row.name).exclude(pk=row.pk).exists():
        raise DomainError("duplicate_name", f"A component called {row.name} already exists.", DUPLICATE_COMPONENT,
                          status_code=400)
    try:
        with transaction.atomic():
            row.save()
    except IntegrityError as exc:
        if "component_name_unique" not in str(exc):
            raise
        raise DomainError("duplicate_name", f"A component called {row.name} already exists.", DUPLICATE_COMPONENT,
                          status_code=400) from None


@transaction.atomic
def create_component(*, actor, **values) -> Component:
    row = Component(**{k: v for k, v in values.items() if k in COMPONENT_FIELDS})
    _save_component(row)
    audit.log(actor, "create", "catalog_component", row.pk, None, _component_snapshot(row))
    return row


@transaction.atomic
def update_component(*, actor, component_id, **changes) -> Component:
    """Change a component; a new cost is audited with its old value. The bills of materials that use it are priced
    from the new one, and the ready-made designs at those sizes and frames are priced again (#320)."""
    row = Component.objects.select_for_update().filter(pk=component_id).first()
    if row is None:
        raise NotFound("Component not found.")
    before = _component_snapshot(row)
    for field, value in changes.items():
        if field in COMPONENT_FIELDS:
            setattr(row, field, value)
    _save_component(row)
    after = _component_snapshot(row)
    changed = [k for k in after if after[k] != before[k]]
    if changed:
        audit.log(actor, "update", "catalog_component", row.pk, {k: before[k] for k in changed},
                  {k: after[k] for k in changed})
    if "unit_cost" in changed:
        from . import bom

        bom.reprice_designs(bom.owners_using(row))  # ready-made designs follow the new cost (#320)
    return row
