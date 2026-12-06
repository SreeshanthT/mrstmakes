"""A product's photos, print file and print configuration (docs/05 "product", "product_image"; #335).

Uploads come in two steps, as a design's artwork does: a fresh key and a signed link to PUT the file to, then a
confirm that checks the file arrived. A replaced or removed file is deleted after commit. Every change is audited on
the product."""
import secrets
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from rest_framework.exceptions import NotFound

from apps.core import audit
from apps.core.exceptions import DomainError

from .models import Product, ProductImage

IMAGE_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
MAX_IMAGE = 10 * 1024 * 1024
MAX_IMAGES = 12
STL_TYPES = ("model/stl", "application/sla", "application/vnd.ms-pki.stl", "application/octet-stream")
MAX_STL = 100 * 1024 * 1024
SLICED_TYPES = ("model/3mf", "application/vnd.ms-package.3dmanufacturing-3dmodel+xml", "application/octet-stream")
MAX_SLICED = 50 * 1024 * 1024
MAX_SPECS = 20
MAX_PLATE_GRAMS = Decimal("100000")
MAX_PLATE_MINUTES = 100000


def _invalid(fields: dict) -> DomainError:
    return DomainError("validation_error", "Some inputs are not valid", fields, status_code=400)


def _locked(product_id) -> Product:
    product = Product.objects.select_for_update().filter(pk=product_id, deleted_at__isnull=True).first()
    if product is None:
        raise NotFound("Product not found.")
    return product


def _log(actor, product, before: dict, after: dict) -> None:
    changed = [k for k in after if after.get(k) != before.get(k)]
    if changed:
        audit.log(actor, "update", "catalog_product", product.pk, {k: before.get(k) for k in changed},
                  {k: after[k] for k in changed})


def _arrived(key: str, limit: int, what: str) -> None:
    """The uploaded file is there and not too big; one too big is deleted (400 file_too_large)."""
    from apps.core import storage

    if not storage.exists(key):
        raise DomainError("file_missing", f"The {what} has not arrived; upload it again.", {})
    if storage.size(key) > limit:
        storage.delete(key)
        raise DomainError("file_too_large", f"The {what} is larger than {limit // (1024 * 1024)} MB.", {},
                          status_code=400)


# ---- photos ------------------------------------------------------------------------------------------------

@transaction.atomic
def start_image(*, actor, product_id, content_type, alt="") -> tuple[ProductImage, str]:
    """Step 1 of a new photo: its row (not ready yet) and a signed link to PUT the file to. Returns both."""
    from apps.core import storage

    if content_type not in IMAGE_TYPES:
        raise _invalid({"content_type": [f"Must be one of {', '.join(sorted(IMAGE_TYPES))}."]})
    product = _locked(product_id)
    if product.images.filter(ready=True).count() >= MAX_IMAGES:
        raise _invalid({"images": [f"At most {MAX_IMAGES} photos."]})
    # a photo asked for but never confirmed is dropped when the next one starts
    for stale in product.images.filter(ready=False):
        storage.delete_after_commit(stale.key)
        stale.delete()
    last = product.images.order_by("-sort_order").first()
    image = ProductImage.objects.create(
        product=product, key=f"catalog/products/{product.pk}/{secrets.token_hex(8)}.{IMAGE_TYPES[content_type]}",
        alt=" ".join(str(alt or "").split())[:160], sort_order=(last.sort_order + 1) if last else 1)
    return image, storage.upload_url(image.key, content_type)


@transaction.atomic
def confirm_image(*, actor, product_id, image_id) -> ProductImage:
    product = _locked(product_id)
    image = product.images.filter(pk=image_id).first()
    if image is None:
        raise NotFound("Photo not found.")
    if not image.ready:
        _arrived(image.key, MAX_IMAGE, "photo")
        image.ready = True
        image.save(update_fields=["ready", "updated_at"])
        audit.log(actor, "create", "catalog_productimage", image.pk, None,
                  {"product": product.pk, "sort_order": image.sort_order})
    return image


@transaction.atomic
def update_image(*, actor, product_id, image_id, alt=None, sort_order=None) -> ProductImage:
    product = _locked(product_id)
    image = product.images.filter(pk=image_id, ready=True).first()
    if image is None:
        raise NotFound("Photo not found.")
    before = {"alt": image.alt, "sort_order": image.sort_order}
    if alt is not None:
        image.alt = " ".join(str(alt).split())[:160]
    if sort_order is not None:
        image.sort_order = sort_order
    image.save(update_fields=["alt", "sort_order", "updated_at"])
    after = {"alt": image.alt, "sort_order": image.sort_order}
    changed = [k for k in after if after[k] != before[k]]
    if changed:
        audit.log(actor, "update", "catalog_productimage", image.pk, {k: before[k] for k in changed},
                  {k: after[k] for k in changed})
    return image


@transaction.atomic
def remove_image(*, actor, product_id, image_id) -> None:
    from apps.core import storage

    product = _locked(product_id)
    image = product.images.filter(pk=image_id).first()
    if image is None:
        raise NotFound("Photo not found.")
    storage.delete_after_commit(image.key)
    pk = image.pk
    image.delete()
    audit.log(actor, "delete", "catalog_productimage", pk, {"product": product.pk}, None)
    from .shop import unlist_if_unlistable

    unlist_if_unlistable(actor=actor, product=product)  # its last photo: off the shop (#338)


# ---- the print file and the sliced file ----------------------------------------------------------------------

@transaction.atomic
def start_file(*, actor, product_id, kind, content_type) -> str:
    """Step 1 of a new STL (`kind` "stl") or sliced Bambu .3mf (`kind` "sliced"): a pending key and a signed link.
    The current file stays until step 2 finds the new one."""
    from apps.core import storage

    types, ext, field = (STL_TYPES, "stl", "stl_pending_key") if kind == "stl" else \
        (SLICED_TYPES, "gcode.3mf", "sliced_pending_key")
    if content_type not in types:
        raise _invalid({"content_type": [f"Must be one of {', '.join(types)}."]})
    product = _locked(product_id)
    storage.delete_after_commit(getattr(product, field))
    setattr(product, field, f"catalog/products/{product.pk}/{kind}-{secrets.token_hex(8)}.{ext}")
    product.save(update_fields=[field, "updated_at"])
    return storage.upload_url(getattr(product, field), content_type)


@transaction.atomic
def confirm_stl(*, actor, product_id) -> Product:
    from apps.core import storage

    product = _locked(product_id)
    if not product.stl_pending_key:
        raise DomainError("no_pending_file", "Ask for an upload link first.", {})
    _arrived(product.stl_pending_key, MAX_STL, "STL")
    before = {"stl_key": product.stl_key}
    storage.delete_after_commit(product.stl_key)
    product.stl_key, product.stl_pending_key = product.stl_pending_key, ""
    product.save(update_fields=["stl_key", "stl_pending_key", "updated_at"])
    _log(actor, product, before, {"stl_key": product.stl_key})
    return product


@transaction.atomic
def confirm_sliced(*, actor, product_id) -> Product:
    """Step 2 of a sliced file: every plate's time and grams, divided by the units on a plate, become the grams and
    minutes of one unit. 400 no_estimate for a file without a slicer estimate (the file is dropped, the numbers
    stay)."""
    from apps.core import storage
    from apps.production.slice_totals import read_totals

    product = _locked(product_id)
    key = product.sliced_pending_key
    if not key:
        raise DomainError("no_pending_file", "Ask for an upload link first.", {})
    _arrived(key, MAX_SLICED, "sliced file")
    head = storage.read_head(key, MAX_SLICED + 1)
    if len(head) > MAX_SLICED:  # what was read, not an earlier HEAD, decides (the link stays valid a while)
        storage.delete(key)
        raise DomainError("file_too_large", f"The sliced file is larger than {MAX_SLICED // (1024 * 1024)} MB.", {},
                          status_code=400)
    totals = read_totals(head)
    if totals is not None and (totals[0] > MAX_PLATE_MINUTES or Decimal(str(totals[1])) > MAX_PLATE_GRAMS):
        totals = None  # numbers no real plate has: treated as a file without an estimate
    if totals is None:
        storage.delete(key)
        raise DomainError("no_estimate", "This file has no slicer estimate. Slice it in Bambu Studio or OrcaSlicer "
                          "and export the sliced file (File > Export > Export plate sliced file).", {},
                          status_code=400)
    minutes, grams = totals
    before = {"sliced_3mf_key": product.sliced_3mf_key, "weight_g": str(product.weight_g),
              "print_minutes": product.print_minutes}
    storage.delete_after_commit(product.sliced_3mf_key)
    product.sliced_3mf_key, product.sliced_pending_key = key, ""
    product.plate_grams = Decimal(str(grams)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    product.plate_minutes = minutes
    per_unit(product)
    product.save(update_fields=["sliced_3mf_key", "sliced_pending_key", "plate_grams", "plate_minutes", "weight_g",
                                "print_minutes", "updated_at"])
    _log(actor, product, before, {"sliced_3mf_key": product.sliced_3mf_key, "weight_g": str(product.weight_g),
                                  "print_minutes": product.print_minutes})
    return product


def per_unit(product) -> None:
    """The grams and minutes of one unit from the sliced file's plate totals and the units on a plate (set on the
    product, not saved). Nothing to do without a sliced file."""
    if product.plate_grams is None or product.plate_minutes is None:
        return
    units = max(1, product.units_per_plate)
    product.weight_g = (product.plate_grams / units).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    product.print_minutes = max(1, round(product.plate_minutes / units))


# ---- specs and print configuration ---------------------------------------------------------------------------

def clean_specs(raw) -> list[dict]:
    """[{"label", "value"}]: tidied, empty rows dropped, at most MAX_SPECS, each part at most 80 characters."""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_SPECS:
        raise _invalid({"specs": [f"A list of at most {MAX_SPECS} label and value pairs."]})
    out = []
    for row in raw:
        if not isinstance(row, dict):
            raise _invalid({"specs": ["Each line needs a label and a value."]})
        label = " ".join(str(row.get("label") or "").split())
        value = " ".join(str(row.get("value") or "").split())
        if not label and not value:
            continue
        if not label or not value or len(label) > 80 or len(value) > 80:
            raise _invalid({"specs": ["Each line needs a label and a value of at most 80 characters."]})
        out.append({"label": label, "value": value})
    return out


def check_profiles(*, process_profile, filament_profile) -> None:
    """A product's own profiles must be active and of the right kind (400 naming the field)."""
    errors = {}
    for field, profile, kind in (("process_profile", process_profile, "process"),
                                 ("filament_profile", filament_profile, "filament")):
        if profile is not None and (profile.kind != kind or not profile.active):
            errors[field] = [f"Choose an active {kind} profile."]
    if errors:
        raise _invalid(errors)


def estimated_price(product, cache: dict | None = None) -> Decimal | None:
    """What one unit would sell for on the Website from its grams and minutes per unit (the print configuration),
    before any batch has a real cost: `price_from_estimate` on the store pricing printer and the filament price of
    the lithophane setting. None without numbers, or when the store cannot price. `cache` (one per answer) holds the
    channel, printer and filament price, read once for a whole list."""
    from apps.sales.models import Channel
    from apps.sales.services import _setting, price_from_estimate, store_pricing_printer

    if not product.weight_g or not product.print_minutes:
        return None
    cache = {} if cache is None else cache
    try:
        if "channel" not in cache:
            cache["channel"] = Channel.objects.filter(code="website", active=True).first()
            cache["printer"] = store_pricing_printer() if cache["channel"] else None
            cache["cost_per_kg"] = _setting("lithophane_cost_per_kg") if cache["channel"] else None
        if cache["channel"] is None:
            return None
        return price_from_estimate(grams=product.weight_g, minutes=product.print_minutes, printer=cache["printer"],
                                   cost_per_kg=cache["cost_per_kg"], channel=cache["channel"])["suggested_price"]
    except DomainError:
        cache["channel"] = None
        return None
