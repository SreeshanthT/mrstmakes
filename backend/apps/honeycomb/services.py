"""Honeycomb wall art: business rules (docs/honeycomb.md; docs/06 "/honeycomb/frame-sizes/")."""
from __future__ import annotations

import secrets
import unicodedata
from decimal import Decimal
from pathlib import Path

from django.db import IntegrityError, transaction
from rest_framework.exceptions import NotFound

from apps.core import audit
from apps.core.exceptions import DomainError
from apps.core.services import photo_product_on_sale, require_photo_product

from . import engine
from .models import FrameSize

SIZE_FIELDS = ("name", "style", "shape", "art_width_mm", "art_height_mm", "frame_width_mm", "allow_portrait",
               "allow_landscape", "addon_name", "product", "process_profile", "filament_profile",
               "white_filament_profile", "stand_portrait", "stand_landscape",
               "active", "sort_order")
FKS = ("product", "process_profile", "filament_profile", "white_filament_profile", "stand_portrait",
       "stand_landscape")


def _invalid(errors: dict) -> DomainError:
    return DomainError("validation_error", "Some inputs are not valid", errors, status_code=400)


def snapshot(size: FrameSize) -> dict:
    """As stored, whatever was passed ("12" and "12.0" are the same frame width)."""
    out = {}
    for f in SIZE_FIELDS:
        value = getattr(size, f"{f}_id" if f in FKS else f)
        field = FrameSize._meta.get_field(f)
        if field.get_internal_type() == "DecimalField" and value is not None:
            value = format(Decimal(value), f".{field.decimal_places}f")
        out[f] = value
    return out


def orientations(size: FrameSize) -> list[dict]:
    """Each offered orientation with what the panel needs to draw it and the printed size, and the spec fields the
    store's live preview builds its cells from (web-shared/honeycomb/cells.ts `Spec`: art, outer and the rest)."""
    out = []
    for orient in size.orientations():
        spec = size.spec(orient)
        out.append({"orient": orient, "outer_mm": spec["outer"], "panels": spec["panels"], "split": spec["split"],
                    "origin": spec["origin"], "art_poly": spec["art_poly"], "outer_poly": spec["outer_poly"],
                    "art": spec["art"], "outer": spec["outer"]})
    return out


def problem(size: FrameSize) -> str | None:
    """Why this size cannot be printed on the A1 (the engine's rule), or None."""
    return engine.spec_problem(size.spec("portrait"))


def offer_problem(size: FrameSize) -> str | None:
    """Why the store cannot offer this frame (#327), or None: the printer cannot make it; a two-colour frame without a
    white filament."""
    why = problem(size)
    if why:
        return why
    if size.style in (FrameSize.Style.DUO, FrameSize.Style.LINE) and not _white_ready(size):
        return "Choose a white filament profile: this frame prints in two colours."
    return None


def _check(size: FrameSize, *, check_product: bool, check_profiles: bool = True, check_stands: bool = True) -> None:
    """The size's rules as 400s naming the field, before the database constraints would refuse it."""
    from apps.catalog.models import Product
    from apps.production.models import SlicerProfile

    errors = {}
    size.name = " ".join(unicodedata.normalize("NFC", size.name or "").split())
    size.addon_name = " ".join((size.addon_name or "").split())
    if not size.name:
        errors["name"] = ["This field may not be blank."]
    for field in ("art_width_mm", "art_height_mm"):
        if not Decimal("60") <= getattr(size, field) <= Decimal("480"):
            errors[field] = ["Between 60 and 480 mm."]
    if not Decimal("9") <= size.frame_width_mm <= Decimal("30"):
        errors["frame_width_mm"] = ["Between 9 and 30 mm (9 mm or more leaves room for the keyholes)."]
    if size.style not in FrameSize.Style.values:
        errors["style"] = [f"One of: {', '.join(FrameSize.Style.values)}."]
    sides_ok = "art_width_mm" not in errors and "art_height_mm" not in errors
    if not (size.allow_portrait or size.allow_landscape) and not (sides_ok and size.is_round):
        errors["allow_portrait"] = ["Allow at least one orientation."]
    if not errors:
        why = problem(size)
        if why:
            errors["art_width_mm"] = [why]
    if check_product:
        product = Product.objects.filter(pk=size.product_id).first()
        if product is None or product.deleted_at is not None or not (
                product.category == Product.Category.HONEYCOMB and product.tracking_level == Product.Tracking.UNIT):
            errors["product"] = ["Choose a unit-tracked honeycomb product."]
    for field, kind in (("process_profile", "process"), ("filament_profile", "filament"),
                        ("white_filament_profile", "filament")) if check_profiles else ():
        pk = getattr(size, f"{field}_id")
        # under a lock, so a profile made inactive at the same moment cannot be chosen (edit_profile locks it)
        profile = SlicerProfile.objects.select_for_update().filter(pk=pk).first() if pk else None
        if pk and (profile is None or profile.kind != kind or not profile.active):
            errors[field] = [f"Choose an active {kind} profile, or none for the honeycomb default."]
    for field in ("stand_portrait", "stand_landscape") if check_stands else ():
        pk = getattr(size, f"{field}_id")
        # under a lock, as the profiles are, so a stand removed at the same moment cannot be linked
        stand = Product.objects.select_for_update().filter(pk=pk).first() if pk else None
        if pk and (stand is None or stand.category != Product.Category.ACCESSORY or stand.deleted_at is not None
                   or not stand.active or stand.tracking_level != Product.Tracking.BATCH):
            errors[field] = ["Choose a batch-tracked accessory product (a stand made with Make the stand products)."]
    if errors:
        raise _invalid(errors)
    taken = FrameSize.objects.filter(name__iexact=size.name, shape=size.shape, style=size.style) \
        .exclude(pk=size.pk).exists()
    if taken:
        raise _duplicate(size)


def _duplicate(size) -> DomainError:
    return DomainError("duplicate_name", f"A {size.get_shape_display().lower()} called {size.name} already exists "
                       f"for {size.get_style_display()}.",
                       {"name": ["A size of this product and shape with this name already exists (any case)."]},
                       status_code=400)


def _save(size: FrameSize) -> None:
    try:
        with transaction.atomic():
            size.save()
    except IntegrityError as exc:
        if "frame_size_name_unique_per_shape" not in str(exc):
            raise
        raise _duplicate(size) from None


@transaction.atomic
def create_size(*, actor, **values) -> FrameSize:
    size = FrameSize(**{k: v for k, v in values.items() if k in SIZE_FIELDS})
    _check(size, check_product=True)
    _save(size)
    audit.log(actor, "create", "honeycomb_framesize", size.pk, None, snapshot(size))
    return size


@transaction.atomic
def update_size(*, actor, size_id, **changes) -> FrameSize:
    size = FrameSize.objects.select_for_update().filter(pk=size_id).first()
    if size is None:
        raise NotFound("Frame size not found.")
    before = snapshot(size)
    product_before = size.product_id
    profiles_before = (size.process_profile_id, size.filament_profile_id, size.white_filament_profile_id)
    stands_before = (size.stand_portrait_id, size.stand_landscape_id)
    for field, value in changes.items():
        if field in SIZE_FIELDS:
            setattr(size, field, value)
    _unlink_stale_stands(size, before)
    if any(snapshot(size)[f] != before[f] for f in GEOMETRY):
        _unlink_frame_design_stock(actor, size)  # pieces printed at the old size are not this frame any more
    # the product and the profiles are checked when they are chosen, so a size can still be made inactive if
    # one of them changed since
    _check(size, check_product=size.product_id != product_before,
           check_profiles=(size.process_profile_id, size.filament_profile_id,
                           size.white_filament_profile_id) != profiles_before,
           check_stands=(size.stand_portrait_id, size.stand_landscape_id) != stands_before)
    _save(size)
    after = snapshot(size)
    changed = [k for k in after if after[k] != before[k]]
    if changed:
        audit.log(actor, "update", "honeycomb_framesize", size.pk, {k: before[k] for k in changed},
                  {k: after[k] for k in changed})
    if "style" in changed:
        _reprice_designs_at(actor, size)
    return size


GEOMETRY = ("shape", "art_width_mm", "art_height_mm", "frame_width_mm")


def _unlink_stale_stands(size: FrameSize, before: dict) -> None:
    """A stand is made for the frame's shape and size (its slot follows the bottom edge), so a new geometry unlinks
    both stands, and an orientation no longer offered unlinks its own. The stand products stay in the catalogue with
    their stock; Make the stand products makes ones that fit."""
    now = snapshot(size)
    if any(now[f] != before[f] for f in GEOMETRY):
        size.stand_portrait = size.stand_landscape = None
        return
    offered = size.orientations()
    if "portrait" not in offered:
        size.stand_portrait = None
    if "landscape" not in offered:
        size.stand_landscape = None


def _reprice_designs_at(actor, size: FrameSize) -> None:
    """A frame's product changed (#327): the ready-made designs priced at it were built and sliced for the old one,
    so each is priced again, off sale until its new prices are in, as "Price again" does."""
    from .models import HoneycombDesign, HoneycombDesignPrice

    ids = (HoneycombDesignPrice.objects.filter(frame=size, design__status=HoneycombDesign.Status.READY)
           .values_list("design_id", flat=True).distinct())
    for design_id in sorted(set(ids)):
        reprice_design(actor=actor, design_id=design_id)


@transaction.atomic
def copy_size(*, actor, size_id, style, name=None) -> tuple[FrameSize, list[str]]:
    """A new frame for another honeycomb product with this one's sizes, product, profiles, stands and bill of
    materials (#327; the stands fit any style of the same frame, #336). A printed part's sliced file is not shared:
    the copy keeps its numbers as typed ones. Returns the copy and the lines left out (an inactive component, a
    printed part still waiting for its file), which the caller shows."""
    from apps.catalog import bom
    from apps.catalog.models import BomLine

    source = FrameSize.objects.filter(pk=size_id).first()
    if source is None:
        raise NotFound("Frame size not found.")
    if style not in FrameSize.Style.values:
        raise _invalid({"style": [f"One of: {', '.join(FrameSize.Style.values)}."]})
    values = {f: getattr(source, f) for f in SIZE_FIELDS if f != "style"}
    values.update(style=style, name=name or source.name)
    copy = FrameSize(**values)
    if len(copy.name or "") > FrameSize._meta.get_field("name").max_length:
        raise _invalid({"name": ["At most 60 characters."]})
    _check(copy, check_product=True)
    _save(copy)
    audit.log(actor, "create", "honeycomb_framesize", copy.pk, None, {**snapshot(copy), "copied_from": source.pk})
    skipped = []
    for line in bom.lines(source):
        if line.kind == BomLine.Kind.COMPONENT:
            if line.component.active:
                bom.add_line(actor=actor, owner=copy, component_id=line.component_id, qty=line.qty,
                             sort_order=line.sort_order)
            else:
                skipped.append(f"{line.component.name} (inactive component)")
        elif line.grams is not None and line.minutes is not None:
            bom.add_printed(actor=actor, owner=copy, name=line.name, source="typed", grams=line.grams,
                            minutes=line.minutes, filament_cost_per_kg=line.filament_cost_per_kg,
                            sort_order=line.sort_order)
        else:
            skipped.append(f"{line.name} (waiting for its sliced file)")
    return copy, skipped


@transaction.atomic
def make_stands(*, actor, size_id) -> list:
    """The desk stands of this frame as products of their own (#336): for each orientation it offers without a stand,
    a batch-tracked accessory "Desk stand – <frame>" with its size in the specs, linked to the frame; its STL is made
    from the frame on the honeycomb worker (build_stand). A linked stand still without an STL (its build failed or
    was lost) has it made again. Returns the products made."""
    from apps.catalog.models import Product

    from . import tasks

    size = FrameSize.objects.select_for_update().filter(pk=size_id).first()
    if size is None:
        raise NotFound("Frame size not found.")
    if problem(size):
        raise _invalid({"frame": [problem(size)]})
    made = []
    for orient in size.orientations():
        field = "stand_portrait" if orient == "portrait" else "stand_landscape"
        linked = getattr(size, field)
        if linked is not None:
            if not linked.stl_key:
                transaction.on_commit(lambda pk=linked.pk, o=orient: tasks.build_stand.delay(size.pk, o, pk))
            continue
        spec = size.spec(orient)
        length, depth = engine.stand_size(spec)
        label = size.get_shape_display().lower() + ("" if size.is_round else f", {orient}")
        base = sku = f"STAND-{size.pk}-{orient[0].upper()}"
        n = 1
        while Product.objects.filter(sku=sku).exists():  # made before and unlinked since: a fresh one
            n += 1
            sku = f"{base}-{n}"
        product = Product.objects.create(
            sku=sku, name=f"Desk stand – {size.name} {label}"[:160], category=Product.Category.ACCESSORY,
            tracking_level=Product.Tracking.BATCH, filament_material="PLA", filament_colour="Black",
            units_per_plate=1,
            specs=[{"label": "Fits", "value": f"{size.name} {label} frame"[:80]},
                   {"label": "Size", "value": f"{length:.0f} x {depth:.0f} x {engine.STAND_H:.0f} mm"}],
            store_description="A printed desk stand: the frame slides into its slot and leans back a little.")
        audit.log(actor, "create", "catalog_product", product.pk, None,
                  {"sku": product.sku, "name": product.name, "made_for_frame": size.pk, "orient": orient})
        before = snapshot(size)
        setattr(size, field, product)
        size.save(update_fields=[field, "updated_at"])
        audit.log(actor, "update", "honeycomb_framesize", size.pk, {field: before[field]}, {field: product.pk})
        transaction.on_commit(lambda pk=product.pk, o=orient: tasks.build_stand.delay(size.pk, o, pk))
        made.append(product)
    return made


def run_build_stand(size_id: int, orient: str, product_id: int) -> str:
    """Make a stand product's STL from its frame (honeycomb worker: manifold3d) and store it on the product."""
    import logging

    from apps.catalog.models import Product
    from apps.core import storage

    size = FrameSize.objects.filter(pk=size_id).first()
    product = Product.objects.filter(pk=product_id).first()
    if size is None or product is None or orient not in size.orientations():
        return "skipped"
    try:
        mesh = engine._to_trimesh(engine.make_stand(size.spec(orient)))
        key = storage.put_bytes(f"catalog/products/{product.pk}/stand-{secrets.token_hex(6)}.stl",
                                mesh.export(file_type="stl"), "model/stl")
    except Exception:  # noqa: BLE001 - the panel shows the stand without an STL; Make the stand products tries again
        logging.getLogger(__name__).exception("Stand STL for frame %s %s failed", size_id, orient)
        audit.log(None, "update", "catalog_product", product.pk, None, {"stl_build": "failed",
                                                                     "made_from_frame": size.pk})
        return "failed"
    with transaction.atomic():
        locked = Product.objects.select_for_update().get(pk=product.pk)
        old = locked.stl_key
        locked.stl_key = key
        locked.save(update_fields=["stl_key", "updated_at"])
        storage.delete_after_commit(old)
    audit.log(None, "update", "catalog_product", product.pk, {"stl_key": bool(old)}, {"stl_key": True,
                                                                                    "made_from_frame": size.pk})
    return "built"


# ---- the store: options and quotes (docs/06 "/store/honeycomb/") ---------------------------------------------

UPLOAD_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
MAX_PHOTO_BYTES = 10 * 1024 * 1024
MAX_PHOTO_PIXELS = 40_000_000  # refuse bigger photos before decoding them fully
PREPARE_STUCK_MINUTES = 20  # preparing this long after the worker began: it died
PREPARE_QUEUE_HOURS = 6  # never begun this long after submit: no worker is running
PREPARED_LINK_SECONDS = 600
FAILED_MESSAGE = "We could not prepare this photo. Try another one: a clear, well-lit portrait works best."
OUR_FAULT_MESSAGE = "Something went wrong on our side while preparing your photo. Please try again a little later."
IMAGE_FORMATS = ["JPEG", "PNG", "WEBP"]  # what the upload allows; no other decoder ever runs on a customer file
PREPARE_ATTEMPTS = 2  # one retry covers a passing storage hiccup; a bad photo fails twice


def _keep_hours() -> int:
    from django.conf import settings

    return int(getattr(settings, "HONEYCOMB_QUOTE_KEEP_HOURS", 48))


OPTIONS_CACHE_SECONDS = 600


def store_options(style: str = "honeycomb") -> dict:
    """One honeycomb product's active frames (#327) with a "from" price and the drawing of each offered
    orientation, and the engine numbers the browser needs to draw the same cells the print will have
    (docs/honeycomb.md). Cached whole, under the frames' versions and the store's price fingerprint, so any change
    shows at once."""
    if style not in FrameSize.Style.values:
        raise _invalid({"style": [f"One of: {', '.join(FrameSize.Style.values)}."]})
    from django.core.cache import cache
    from django.db.models import Count, Max

    from apps.store.services import _fingerprint

    agg = FrameSize.objects.aggregate(n=Count("pk"), at=Max("updated_at"))
    fingerprint = _fingerprint()
    key = f"honeycomb:options:{style}:{agg['n']}@{agg['at'].timestamp() if agg['at'] else 0}:{fingerprint}"
    answer = cache.get(key)
    if answer is None:
        answer = _build_options(fingerprint, style)
        cache.set(key, answer, OPTIONS_CACHE_SECONDS)
    return _with_stands(answer)


def stand_offers(frames) -> dict:
    """{(frame id, orient): {sku, name, price, image_url}} for each frame's desk stand (#340) while it is listed in
    the shop and in stock; a frame and orientation without one is missing (the store hides the option). Read live:
    stock changes far more often than the cached options."""
    from apps.catalog.shop import listed_products, photos_of
    from apps.core import storage
    from apps.inventory.services import available_by_product

    wanted = {}
    for f in frames:
        for orient, pk in (("portrait", f.stand_portrait_id), ("landscape", f.stand_landscape_id)):
            if pk:
                wanted[(f.pk, orient)] = pk
    if not wanted:
        return {}
    listed = {p.pk: p for p in listed_products().filter(pk__in=set(wanted.values())).prefetch_related("images")}
    stock = available_by_product(list(listed))
    out = {}
    for key, pk in wanted.items():
        product = listed.get(pk)
        if product is None or stock.get(pk, 0) <= 0:
            continue
        photos = photos_of(product)
        out[key] = {"sku": product.sku, "name": product.name, "price": str(product.store_price),
                    "image_url": storage.download_url(photos[0].key) if photos else None}
    return out


def _with_stands(answer: dict) -> dict:
    """The cached options with each frame's stands as they are now (#340)."""
    ids = [f["id"] for f in answer["frames"]]
    offers = stand_offers(FrameSize.objects.filter(pk__in=ids))
    frames = [{**f, "stands": {o: offers.get((f["id"], o)) for o in ("portrait", "landscape")}}
              for f in answer["frames"]]
    return {**answer, "frames": frames, "on_sale": photo_product_on_sale(answer["style"])}


def _build_options(fingerprint: str, style: str) -> dict:
    from apps.store.services import _turnaround_days

    frames = []
    for size in FrameSize.objects.filter(active=True, style=style).order_by("sort_order", "id"):
        if offer_problem(size):
            continue  # a size the store cannot make or price is never offered
        frames.append({"id": size.pk, "name": size.name, "style": size.style, "shape": size.shape,
                       "addon_name": size.addon_name,
                       "from_price": _money(from_price(size, fingerprint=fingerprint)),
                       "line_from_price": None,  # each product has its own frames now (#327); dropped with #328
                       "orientations": orientations(size)})
    return {
        "style": style,
        "frames": frames,
        "engine": {"detail_cell": {str(k): v for k, v in engine.DETAIL_CELL.items()}, "defaults": engine.DEFAULTS,
                   "limits": {k: list(v) for k, v in engine.LIMITS.items()}, "min_wall": engine.MIN_WALL,
                   "bg_wall": engine.BG_WALL, "gamma": engine.GAMMA, "dark_exp": engine.DARK_EXP,
                   "lattice_t": engine.LATTICE_T, "frame_t": engine.FRAME_T,
                   # line art (#309, drawn in the browser by #310)
                   "styles": list(STORE_STYLES), "line_step": engine.LINE_STEP, "line_grow": engine.LINE_GROW,
                   "line_min_area": engine.LINE_MIN_AREA, "line_t": engine.LINE_T,
                   # black & white and the desk stand (#326, drawn in the browser by #328)
                   "duo_wall": engine.DUO_WALL, "duo_bg_wall": engine.DUO_BG_WALL,
                   "duo_solid_t": engine.DUO_SOLID_T, "duo_ink": engine.DUO_INK, "stand_h": engine.STAND_H,
                   "stand_sink": engine.STAND_SINK, "stand_taper": engine.STAND_TAPER,
                   # the black & white colour cap, for the panel's 3D preview (#368)
                   "cap_t": engine.CAP_T},
        "eta_days": _turnaround_days(), "currency": "INR",
    }


def _white_ready(size: FrameSize) -> bool:
    """Line art needs a white filament for this frame (its own or the default): without one, no line-art price is
    offered, since every price request would fail after the build."""
    from apps.production.profiles import resolve

    try:
        resolve("honeycomb", size, colour="white")
    except DomainError:
        return False
    return True


def _money(value) -> str | None:
    return None if value is None else str(value)


def _quote_folder(quote) -> str:
    return f"store/honeycomb/{quote.token}"


def _quote_key(quote, name) -> str:
    return f"{_quote_folder(quote)}/{name}"


def _run_key(quote, started: str, name) -> str:
    """Each price run writes under its own folder, so a superseded run can only ever touch its own files."""
    stamp = "".join(ch for ch in started if ch.isdigit())[:20]
    return _quote_key(quote, f"checked/price-{stamp}/{name}")


def _delete_quiet(*keys) -> None:
    import logging

    from apps.core import storage

    for key in keys:
        if key:
            try:
                storage.delete(key)
            except Exception:  # noqa: BLE001 - cleanup must not hide the failure being handled
                logging.getLogger(__name__).warning("Could not delete %s", key, exc_info=True)


def create_quote(*, photo_content_type: str):
    """A new quote and a link to PUT the photo to. The caller has checked Turnstile and consent. The photo
    comes before the product is chosen, so any honeycomb product on sale will do (409 not_on_sale)."""
    import datetime

    from django.utils import timezone

    from apps.core import storage

    from .models import HoneycombQuote

    require_photo_product(*STORE_STYLES)
    now = timezone.now()
    with transaction.atomic():
        quote = HoneycombQuote.objects.create(consent_at=now,
                                              expires_at=now + datetime.timedelta(hours=_keep_hours()))
        quote.photo_key = _quote_key(quote, f"photo.{UPLOAD_TYPES[photo_content_type]}")
        quote.save(update_fields=["photo_key", "updated_at"])
    return quote, storage.upload_url(quote.photo_key, photo_content_type)


def _content_type(key) -> str:
    """By the key's extension (or a bare extension)."""
    ext = key.rsplit(".", 1)[-1]
    return next((t for t, e in UPLOAD_TYPES.items() if e == ext), "application/octet-stream")


def _waiting(token, *, lock=False):
    """The quote, which must still wait for its photo (409 wrong_status otherwise)."""
    from django.utils import timezone

    from .models import HoneycombQuote

    qs = HoneycombQuote.objects.select_for_update() if lock else HoneycombQuote.objects
    quote = qs.filter(token=token, is_test=False).first()
    if quote is None:
        raise NotFound("Quote not found.")
    S = HoneycombQuote.Status
    if quote.status != S.AWAITING_UPLOAD or quote.expires_at <= timezone.now():
        state = "expired" if quote.status == S.AWAITING_UPLOAD else quote.status
        raise DomainError("wrong_status", f"This quote is {state}; start a new one if needed", {"status": state})
    return quote


def new_upload_link(token) -> dict:
    """A fresh upload link while the quote still waits for its photo (the first one lasts only minutes)."""
    from apps.core import storage

    quote = _waiting(token)
    return {"token": quote.token, "photo_upload_url": storage.upload_url(quote.photo_key,
                                                                          _content_type(quote.photo_key))}


def submit_quote(token):
    """The photo is uploaded: check it, seal it where no upload link points, and queue its preparation.
    409 wrong_status / photo_missing; 400 file_empty / file_too_large."""
    from apps.core import storage

    from . import tasks
    from .models import HoneycombQuote

    with transaction.atomic():
        quote = _waiting(token, lock=True)
        if not storage.exists(quote.photo_key):
            raise DomainError("photo_missing", "The photo has not arrived; upload it again (ask for a new link)", {})
        # the upload link still works: size what is read and sealed, never an earlier HEAD (a swap in between)
        data = storage.read_head(quote.photo_key, MAX_PHOTO_BYTES + 1)
        if not data:
            raise DomainError("file_empty", "The photo is empty; upload it again", {"photo": ["Empty file."]},
                              status_code=400)
        if len(data) > MAX_PHOTO_BYTES:
            raise DomainError("file_too_large", "The photo is larger than 10 MB", {"photo": ["At most 10 MB."]},
                              status_code=400)
        folder, name = quote.photo_key.rsplit("/", 1)
        sealed = f"{folder}/checked/{name}"
        storage.put_bytes(sealed, data, _content_type(name))
        storage.delete_after_commit(quote.photo_key)
        quote.photo_key, quote.status = sealed, HoneycombQuote.Status.PREPARING
        quote.save(update_fields=["photo_key", "status", "updated_at"])
        transaction.on_commit(lambda: tasks.prepare_photo.delay(quote.pk))
    return quote


def _open_photo(data: bytes):
    import io

    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(data), formats=IMAGE_FORMATS) as probe:
            width, height = probe.size
        if width * height > MAX_PHOTO_PIXELS:
            raise ValueError(f"The photo has {width * height} pixels (at most {MAX_PHOTO_PIXELS}).")
        image = Image.open(io.BytesIO(data), formats=IMAGE_FORMATS)
        image.load()
        return image
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError) as exc:
        raise ValueError(f"Not a readable image: {type(exc).__name__}: {exc}") from exc


def run_prepare(quote_id) -> str:
    """Cut the person out and store the prepared image (the task, on the honeycomb worker). One retry for a
    passing storage hiccup; a photo that is not an image fails at once."""
    import io
    import logging

    from django.utils import timezone

    from apps.core import storage

    from .models import HoneycombQuote

    log = logging.getLogger(__name__)
    S = HoneycombQuote.Status
    with transaction.atomic():
        quote = HoneycombQuote.objects.select_for_update().filter(pk=quote_id).first()
        if quote is None or quote.status != S.PREPARING:
            return "skipped"
        quote.prepare_started_at = timezone.now()
        quote.save(update_fields=["prepare_started_at", "updated_at"])
    key, reason = "", ""
    for attempt in range(1, PREPARE_ATTEMPTS + 1):
        try:
            prepared = engine.prepare(_open_photo(storage.read_bytes(quote.photo_key)))
            buf = io.BytesIO()
            prepared.save(buf, "PNG")
            key = storage.put_bytes(_quote_key(quote, "checked/prepared.png"), buf.getvalue(), "image/png")
            break
        except Exception as exc:  # noqa: BLE001 - every failure ends on the quote
            reason = f"{type(exc).__name__}: {exc}"
            log.warning("Honeycomb quote %s, prepare attempt %s failed: %s", quote.token, attempt, reason)
            if isinstance(exc, ValueError):
                break  # the same photo fails the same way again
    with transaction.atomic():
        quote = HoneycombQuote.objects.select_for_update().get(pk=quote_id)
        if quote.status != S.PREPARING:  # expired or purged meanwhile: drop what was made
            if key:
                storage.delete_after_commit(key)
            return "skipped"
        if not key:
            # a photo we cannot read is the customer's to change; anything else is ours
            prefix = "" if reason.startswith("ValueError") else "[ours] "
            quote.status, quote.failure_reason = S.FAILED, (prefix + (reason or "Unknown error."))[:500]
            quote.save(update_fields=["status", "failure_reason", "updated_at"])
            return "failed"
        quote.prepared_key, quote.status = key, S.READY
        quote.save(update_fields=["prepared_key", "status", "updated_at"])
    return "ready"


def _state_change(quote):
    """(status, reason) when the quote must change on read: past its time it expires (no alert); stuck
    preparing (the worker died, or never ran) it fails, and stuck pricing it goes back to `ready`, so the
    browser stops waiting."""
    import datetime

    from django.utils import timezone

    from .models import HoneycombQuote

    S = HoneycombQuote.Status
    now = timezone.now()
    if quote.status not in (S.ORDERED, S.EXPIRED, S.FAILED) and quote.expires_at <= now:
        return S.EXPIRED, ""
    if quote.status == S.PRICING:
        # building takes seconds and slicing minutes; this allows for a slicer queue busy with other quotes
        if quote.price_started_at and quote.price_started_at < now - datetime.timedelta(minutes=PRICE_STUCK_MINUTES):
            step = "sliced: is the slicer worker" if quote.stl_zip_key else "built: is the honeycomb worker"
            return S.READY, f"{PRICE_FAILED}[ours] No price after 2 hours, the parts were not {step} running?"
        return None
    if quote.status != S.PREPARING:
        return None
    if quote.prepare_started_at and quote.prepare_started_at < now - datetime.timedelta(minutes=PREPARE_STUCK_MINUTES):
        return S.FAILED, "[ours] The photo was not prepared in time: is the honeycomb worker running?"
    if not quote.prepare_started_at and quote.updated_at < now - datetime.timedelta(hours=PREPARE_QUEUE_HOURS):
        return S.FAILED, "[ours] The honeycomb worker never started this quote: is it running?"
    return None


def refresh_quote(token, include_tests=False):
    """Read the quote; when its state must change, change it under a lock in its own committed transaction (so a
    later refusal cannot roll it back), with the Owner alert sent once it is saved."""
    import logging

    from .models import HoneycombQuote

    quote = HoneycombQuote.objects.filter(token=token).filter(**({} if include_tests else {"is_test": False})).first()
    if quote is None:
        raise NotFound("Quote not found.")
    if _state_change(quote):
        with transaction.atomic():
            quote = HoneycombQuote.objects.select_for_update().get(pk=quote.pk)
            change = _state_change(quote)  # again, under the lock
            if change:
                quote.status, reason = change
                fields = ["status", "updated_at"]
                if reason:
                    quote.failure_reason = reason
                    fields.append("failure_reason")
                    token_ = quote.token
                    transaction.on_commit(lambda: logging.getLogger("apps.core.alerts").error(
                        "Owner alert: honeycomb quote %s: %s", token_, reason.removeprefix(PRICE_FAILED)))
                quote.save(update_fields=fields)
    return quote


def read_quote(token) -> dict:
    """What a customer may see: state, the piece as priced, the prices, a short link to the prepared image; never
    keys, costs or reasons."""
    from apps.core import storage

    from .models import HoneycombQuote

    quote = refresh_quote(token)
    S = HoneycombQuote.Status
    # an ordered quote keeps its files until it is paid (the unit takes them over then): a reload can resume it
    show = quote.status in (S.READY, S.PRICING, S.PRICED, S.ORDERED) and quote.prepared_key
    message = ""
    if quote.status == S.FAILED:
        message = OUR_FAULT_MESSAGE if quote.failure_reason.startswith("[ours]") else FAILED_MESSAGE
    elif quote.status == S.READY and quote.failure_reason.startswith(PRICE_FAILED):
        message = PRICE_FAILED_MESSAGE
    priced = quote.status in (S.PRICED, S.ORDERED)
    return {"token": quote.token, "status": quote.status, "expires_at": quote.expires_at,
            "prepared_url": storage.download_url(quote.prepared_key, PREPARED_LINK_SECONDS) if show else None,
            "frame": {"id": quote.frame_id, "name": quote.frame.name, "shape": quote.frame.shape}
            if quote.frame_id else None,
            "settings": quote.settings or None, "est_price": _money(quote.est_price),
            "final_price": _money(quote.final_price) if priced else None,
            "needs_acceptance": quote.status == S.PRICED and quote.price_accepted_at is None,
            "message": message}


QUOTE_KEY_FIELDS = ("photo_key", "prepared_key", "client_preview_key", "stl_zip_key")


def purge_quotes(now=None) -> dict:
    """Nightly: a quote never ordered loses every file made from the photo once it has expired, and is set
    `expired`. Ordered quotes are left alone (their files belong to the unit). Each quote has its own
    transaction; a storage failure keeps the keys, is alerted, and is retried the next night. Safe to rerun."""
    import datetime
    import logging

    from django.db.models import Q
    from django.utils import timezone

    from apps.core import storage

    from .models import HoneycombQuote

    S = HoneycombQuote.Status
    now = now or timezone.now()
    # a link handed out just before expiry still works for its lifetime: wait that long, so no file can be
    # written after the purge
    cutoff = now - datetime.timedelta(seconds=storage.link_lifetime())
    has_files = ~Q(sliced_keys={})
    for field in QUOTE_KEY_FIELDS:
        has_files |= ~Q(**{field: ""})
    # a design's pricing quote is the design's to replace, never purged here
    candidates = (HoneycombQuote.objects.exclude(status=S.ORDERED).filter(expires_at__lte=cutoff, design__isnull=True)
                  .filter(has_files | ~Q(status=S.EXPIRED)).order_by("id"))
    purged, failed = 0, []
    for quote in candidates:
        try:
            with transaction.atomic():
                locked = HoneycombQuote.objects.select_for_update().get(pk=quote.pk)
                if locked.status == S.ORDERED or locked.expires_at > cutoff:
                    continue
                # the whole folder: stored keys, a never-submitted upload, and anything a worker wrote before
                # it died and saved its key (a prepared image, parts, sliced files)
                storage.delete_folder(_quote_folder(locked))
                for field in QUOTE_KEY_FIELDS:
                    setattr(locked, field, "")
                locked.sliced_keys, locked.status = {}, S.EXPIRED
                locked.save(update_fields=[*QUOTE_KEY_FIELDS, "sliced_keys", "status", "updated_at"])
                audit.log(None, "delete", "honeycomb_quote_files", locked.pk, {"status": quote.status},
                          {"status": "expired"})
                purged += 1
        except Exception as exc:  # noqa: BLE001 - one quote's storage trouble must not stop the others
            failed.append(f"{quote.token}: {type(exc).__name__}: {exc}")
    if failed:
        logging.getLogger("apps.core.alerts").error(
            "Owner alert: %d expired honeycomb quote(s) could not be deleted: %s", len(failed), "; ".join(failed))
    return {"purged": purged, "failed": len(failed)}


# ---- instant estimate (docs/honeycomb.md "Instant estimate"; docs/06 "POST /store/honeycomb/estimate/") ----------

REFERENCE = Path(__file__).resolve().parent / "reference" / "prepared.png"  # the store sample, prepared once
LATTICE_SHARE = (Decimal("0.10"), Decimal("1.05"))  # possible lattice area as a share of the art area
WALL_PER_MM2 = Decimal("2")  # at most this much wall per mm2 of art (the finest detail gives about 1.05)
WALL_SLACK = Decimal("0.5")  # the browser rounds wall_mm: an all-solid picture's wall is the outline, rounded


def _setting(key) -> Decimal:
    from apps.production.services import _rule_setting

    return _rule_setting(key)


def offered_frame(frame_id, orient) -> FrameSize:
    size = FrameSize.objects.filter(pk=frame_id, active=True).first()
    if size is None or orient not in size.orientations() or offer_problem(size):
        raise NotFound("This frame is not offered in that orientation.")
    return size


def grams_minutes(*, lattice_mm2: Decimal, frame_mm2: Decimal, wall_mm: Decimal) -> tuple[Decimal, int]:
    """The fitted formula (#243): grams from the lattice and frame volumes, minutes from grams and wall."""
    from decimal import ROUND_HALF_UP

    lattice_cm3 = lattice_mm2 * Decimal(str(engine.LATTICE_T)) / 1000
    frame_cm3 = frame_mm2 * Decimal(str(engine.FRAME_T - engine.LATTICE_T)) / 1000
    grams = _setting("honeycomb_grams_lattice") * lattice_cm3 + _setting("honeycomb_grams_frame") * frame_cm3
    minutes = (_setting("honeycomb_minutes_a") + _setting("honeycomb_minutes_b") * grams
               + _setting("honeycomb_minutes_c") * wall_mm)
    return (grams.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            max(1, int(minutes.to_integral_value(rounding=ROUND_HALF_UP))))


# the styles the store sells: one product each, with its own frames (#327)
STORE_STYLES = ("honeycomb", "duo", "line")
# the styles a ready-made design can have: one per product (#329)
DESIGN_STYLES = STORE_STYLES
LINE_REF_BLACK_SHARE = Decimal("0.20")  # strokes of the reference portrait, share of the art (0.21 to 0.27 measured)


def _ams(plates: int = 1) -> tuple[Decimal, int]:
    """The AMS allowance of a two-colour piece: (purged grams, extra minutes), per plate (a two-panel piece prints
    each panel on its own plate, with its own colour changes)."""
    from decimal import ROUND_HALF_UP

    minutes = (_setting("honeycomb_ams_minutes") * plates).to_integral_value(rounding=ROUND_HALF_UP)
    return _setting("honeycomb_ams_purge_g") * plates, int(minutes)


def _mesh_stats(size: FrameSize, orient: str, mesh) -> dict:
    """The line-art mesh does not depend on the photo: its wall area and edges inside the art, from the frame and
    the mesh size only (numpy, so the API computes it), cached per version of the frame."""
    from django.core.cache import cache

    # the slider's step: a client's 3.5000001 is 3.5, so the cache holds one entry per real mesh size
    d = round(engine.clean_settings({"mesh": mesh})["mesh"] * 20) / 20
    key = f"honeycomb:mesh:{size.pk}:{orient}:{d}:{size.updated_at.timestamp() if size.updated_at else 0}"
    stats = cache.get(key)
    if stats is None:
        spec = size.spec(orient)
        stats = engine.cell_stats(engine.mesh_cells(spec, d), spec)
        cache.set(key, stats, 24 * 3600)
    return stats


def line_estimate(size: FrameSize, orient: str, *, black_mm2: Decimal, mesh) -> dict:
    """Grams and minutes of a line-art piece (docs/honeycomb.md "Line art"): the printed area is the white mesh
    plus the black strokes less their overlap (the mesh's share of the strokes), through LATTICE_T, so the
    fitted formula of the honeycomb lattice applies; then the AMS allowance. 400 bad_estimate unless the strokes
    fit the art."""
    spec = size.spec(orient)
    art = Decimal(str(engine._area(spec["art_poly"])))
    # the strokes are counted in whole grid squares: along a curved edge a full count can pass the exact area by
    # up to a row of squares round the outline; that much is taken as the whole art, more is refused
    slack = Decimal(str(engine._perimeter(spec["art_poly"]) * engine.LINE_STEP))
    if Decimal(0) <= black_mm2 <= art + slack:
        black_mm2 = min(black_mm2, art)
    if not (Decimal(0) <= black_mm2 <= art):
        raise DomainError("bad_estimate", "These figures do not fit this frame; reload the page and try again",
                          {"black_mm2": [f"Not possible for {size.name}."]}, status_code=400)
    stats = _mesh_stats(size, orient, mesh)
    mesh_mm2 = Decimal(str(stats["lattice_mm2"]))
    printed = mesh_mm2 + black_mm2 * (1 - mesh_mm2 / art)
    frame_mm2 = Decimal(str(engine._area(spec["outer_poly"]))) - art
    grams, minutes = grams_minutes(lattice_mm2=printed, frame_mm2=frame_mm2, wall_mm=Decimal(str(stats["wall_mm"])))
    purge, extra = _ams(spec["panels"])
    return {"grams": (grams + purge).quantize(Decimal("0.01")), "minutes": minutes + extra}


def checked_estimate(size: FrameSize, orient: str, *, lattice_mm2: Decimal | None = None,
                     wall_mm: Decimal | None = None, style: str | None = None, black_mm2: Decimal | None = None,
                     mesh=None) -> dict:
    """Grams, minutes and price from the browser's figures, which must be possible for this frame
    (400 bad_estimate). The frame's product decides the style (#327); a request for another is a 400. Honeycomb
    and black & white: the cell stats; line art (#309): the strokes' area (the mesh is the server's own). The frame
    area is the server's own: it does not depend on the photo. Black & white adds the AMS allowance. The desk stand is a
    product of its own (#336), never in the piece's price."""
    from apps.sales.services import quote_price

    style = style or size.style
    if style != size.style:
        raise _invalid({"style": [f"This frame is for {size.get_style_display()}."]})
    if style == "line":
        est = line_estimate(size, orient, black_mm2=black_mm2 if black_mm2 is not None else Decimal(-1), mesh=mesh)
        least = line_estimate(size, orient, black_mm2=Decimal(0), mesh=mesh)  # no strokes at all
        grams, minutes = max(est["grams"], least["grams"]), max(est["minutes"], least["minutes"])
        price = quote_price(grams=grams, minutes=minutes, parts=size)["suggested_price"]
        return {"grams": grams, "minutes": minutes, "price": price}
    if lattice_mm2 is None or wall_mm is None:
        raise DomainError("bad_estimate", "These figures do not fit this frame; reload the page and try again",
                          {"lattice_mm2": ["Required."]}, status_code=400)
    spec = size.spec(orient)
    art = Decimal(str(engine._area(spec["art_poly"])))
    outline = Decimal(str(engine._perimeter(spec["outer_poly"])))
    errors = {}
    if not (LATTICE_SHARE[0] * art <= lattice_mm2 <= LATTICE_SHARE[1] * art):
        errors["lattice_mm2"] = [f"Not possible for {size.name}."]
    if not (outline - WALL_SLACK <= wall_mm <= outline + WALL_PER_MM2 * art):
        errors["wall_mm"] = [f"Not possible for {size.name}."]
    if errors:
        raise DomainError("bad_estimate", "These figures do not fit this frame; reload the page and try again",
                          errors, status_code=400)
    frame_mm2 = Decimal(str(engine._area(spec["outer_poly"]))) - art
    grams, minutes = grams_minutes(lattice_mm2=lattice_mm2, frame_mm2=frame_mm2, wall_mm=wall_mm)
    # never below the least any picture can need (each figure on its own may pass the bounds in a pair no
    # photo makes, and negative coefficients are allowed): the frame's floor, as lithophanes have
    least = floor(size, orient, frame_mm2)
    grams, minutes = max(grams, least["grams"]), max(minutes, least["minutes"])
    grams, minutes = _extras(size, spec, grams, minutes)
    price = quote_price(grams=grams, minutes=minutes, parts=size)["suggested_price"]
    return {"grams": grams, "minutes": minutes, "price": price}


def _extras(size: FrameSize, spec: dict, grams: Decimal, minutes: int) -> tuple[Decimal, int]:
    """What prints with the piece besides its lattice: black & white's AMS allowance (two colours, per panel). The
    desk stand is a product of its own (#336), priced and stocked apart."""
    if size.style == FrameSize.Style.DUO:
        purge, extra = _ams(spec["panels"])
        grams, minutes = grams + purge, minutes + extra
    return grams.quantize(Decimal("0.01")), minutes


def floor(size: FrameSize, orient: str, frame_mm2: Decimal) -> dict:
    """Grams and minutes of the cheapest lattice the frame can have: no subject at all (only the background
    grid, its thinnest walls), coarsest detail. Cached per version of the frame."""
    from django.core.cache import cache
    from PIL import Image

    key = f"honeycomb:floor:{size.style}:{size.pk}:{orient}:{size.updated_at.timestamp() if size.updated_at else 0}"
    stats = cache.get(key)
    if stats is None:
        spec = size.spec(orient)
        empty = Image.new("LA", (64, 64), (255, 0))  # white, and no subject anywhere
        settings = engine.clean_settings({"detail": 1, "style": size.style})
        stats = engine.cell_stats(engine.make_cells(empty, settings, spec), spec)
        cache.set(key, stats, 24 * 3600)
    grams, minutes = grams_minutes(lattice_mm2=Decimal(str(stats["lattice_mm2"])), frame_mm2=frame_mm2,
                                   wall_mm=Decimal(str(stats["wall_mm"])))
    return {"grams": grams, "minutes": minutes}


def estimate_price(*, frame_id, orient, lattice_mm2: Decimal | None = None, wall_mm: Decimal | None = None,
                   style: str | None = None, black_mm2: Decimal | None = None, mesh=None) -> dict:
    from apps.store.services import _turnaround_days

    size = offered_frame(frame_id, orient)
    require_photo_product(size.style)
    estimate = checked_estimate(size, orient, lattice_mm2=lattice_mm2, wall_mm=wall_mm, style=style,
                                black_mm2=black_mm2, mesh=mesh)
    return {"price": estimate["price"], "eta_days": _turnaround_days(), "currency": "INR"}


def _reference_stats(size: FrameSize, orient: str) -> dict:
    from PIL import Image

    spec = size.spec(orient)
    with Image.open(REFERENCE) as image:
        cells = engine.make_cells(image.copy(), engine.clean_settings({"style": size.style}), spec)
    return engine.cell_stats(cells, spec)


def from_price(size: FrameSize, fingerprint: str | None = None) -> Decimal | None:
    """The price of the reference portrait at the default settings, the lowest over the frame's orientations:
    "from ₹X". Cached per version of the frame and of the store's price inputs; None while the store cannot price
    (no pricing printer or Website channel, a bad setting) or anything else goes wrong for this one frame."""
    import logging

    from django.core.cache import cache

    from apps.store.services import _fingerprint

    fingerprint = fingerprint or _fingerprint()
    style = size.style
    key = f"honeycomb:from:{style}:{size.pk}:{size.updated_at.timestamp() if size.updated_at else 0}:{fingerprint}"
    cached = cache.get(key)
    if cached is not None:
        return cached or None
    try:
        prices = []
        for orient in size.orientations():
            if style == "line":  # the reference portrait's stroke share: the API has no OpenCV to draw them
                art = Decimal(str(engine._area(size.spec(orient)["art_poly"])))
                prices.append(checked_estimate(size, orient, style="line", black_mm2=LINE_REF_BLACK_SHARE * art,
                                               mesh=engine.DEFAULTS["mesh"])["price"])
                continue
            stats = _reference_stats(size, orient)
            prices.append(checked_estimate(size, orient, lattice_mm2=Decimal(str(stats["lattice_mm2"])),
                                           wall_mm=Decimal(str(stats["wall_mm"])))["price"])
        price = min(prices) if prices else None
    except Exception:  # noqa: BLE001 - one frame without a price must not take the whole list down
        logging.getLogger(__name__).warning("No honeycomb from-price for frame %s", size.pk, exc_info=True)
        price = None
    cache.set(key, price or "", 24 * 3600)
    return price


# ---- the exact price (docs/honeycomb.md "Exact price"; #247) ------------------------------------------------------

AUTO_ACCEPT = Decimal("0.10")  # a final price at most 10 % above the estimate needs no second yes
PRICE_STUCK_MINUTES = 120  # no price this long after the request: a worker died or is far behind
PRICE_ATTEMPTS = 2
MAX_PREVIEW_BYTES = 3 * 1024 * 1024  # checked when the order seals the client preview (#249)
PRICE_FAILED_MESSAGE = "We could not work out the price of this design right now. Please try again in a little while."
PRICE_FAILED = "[price] "  # failure_reason prefix while a quote is back at `ready` after a failed price


def _customer_quote(token, *, lock=False):
    from .models import HoneycombQuote

    qs = HoneycombQuote.objects.select_for_update() if lock else HoneycombQuote.objects
    quote = qs.filter(token=token, is_test=False).first()
    if quote is None:
        raise NotFound("Quote not found.")
    return quote


def _start_pricing(quote, size: FrameSize, raw_settings: dict, *, lattice_mm2: Decimal | None,
                   wall_mm: Decimal | None, black_mm2: Decimal | None = None) -> None:
    """Fix the piece (frame, spec snapshot, cleaned settings, estimate), drop any earlier price and its files, and
    queue the build. The caller holds the quote's lock."""
    from django.utils import timezone

    from apps.core import storage

    from . import tasks
    from .models import HoneycombQuote

    # the frame's product is the style unless the request names one (checked_estimate refuses another; #327)
    settings = engine.clean_settings({"style": size.style, **(raw_settings or {}), "frame": size.pk})
    orient = settings["orient"]
    if orient not in size.orientations():
        raise NotFound("This frame is not offered in that orientation.")
    estimate = checked_estimate(size, orient, lattice_mm2=lattice_mm2, wall_mm=wall_mm, style=settings["style"],
                                black_mm2=black_mm2, mesh=settings["mesh"])
    storage.delete_after_commit(quote.stl_zip_key, *(quote.sliced_keys or {}).values())
    quote.frame, quote.frame_spec, quote.settings = size, size.spec(orient), settings
    quote.est_grams, quote.est_minutes, quote.est_price = estimate["grams"], estimate["minutes"], estimate["price"]
    quote.final_grams = quote.final_minutes = quote.final_price = quote.price_accepted_at = None
    quote.price_steps = {}
    quote.stl_zip_key, quote.sliced_keys, quote.slice_profiles, quote.failure_reason = "", {}, {}, ""
    quote.client_preview_key = quote.client_preview_key or _quote_key(quote, "preview.png")
    quote.status, quote.price_started_at = HoneycombQuote.Status.PRICING, timezone.now()
    quote.save()
    started = quote.price_started_at
    transaction.on_commit(lambda: tasks.build_quote.delay(quote.pk, started.isoformat()))


def request_price(token, *, frame_id, settings: dict, lattice_mm2: Decimal | None = None,
                  wall_mm: Decimal | None = None, black_mm2: Decimal | None = None) -> tuple:
    """The customer asks for the final price of the piece as set up. Allowed while `ready` or `priced` (a new
    price after the settings changed); 409 wrong_status otherwise. Returns (quote, link to PUT the preview)."""
    from apps.core import storage

    from .models import HoneycombQuote

    S = HoneycombQuote.Status
    refresh_quote(token)  # committed on its own, so a refusal below cannot undo an expiry
    with transaction.atomic():
        quote = _customer_quote(token, lock=True)
        if quote.status not in (S.READY, S.PRICED):
            raise DomainError("wrong_status", f"This quote is {quote.status}; there is nothing to price now",
                              {"status": quote.status})
        size = FrameSize.objects.filter(pk=frame_id, active=True).first()
        if size is None or offer_problem(size):
            raise NotFound("This frame is not offered.")
        require_photo_product(size.style)
        _start_pricing(quote, size, settings, lattice_mm2=lattice_mm2, wall_mm=wall_mm, black_mm2=black_mm2)
    return quote, storage.upload_url(quote.client_preview_key, "image/png")


def _still_pricing(quote_id, started: str):
    """The quote, locked, if it is still the same price request (not re-priced, expired or purged)."""
    from .models import HoneycombQuote

    quote = HoneycombQuote.objects.select_for_update().filter(pk=quote_id).first()
    if (quote is None or quote.status != HoneycombQuote.Status.PRICING or quote.price_started_at is None
            or quote.price_started_at.isoformat() != started):
        return None
    return quote


def _price_failed(quote_id, started: str, reason: str) -> str:
    """Back to `ready` (the photo stays usable), with the reason for staff and an Owner alert."""
    import logging

    from .models import HoneycombQuote

    with transaction.atomic():
        quote = _still_pricing(quote_id, started)
        if quote is None:
            return "skipped"
        quote.status, quote.failure_reason = HoneycombQuote.Status.READY, (PRICE_FAILED + reason)[:500]
        quote.save(update_fields=["status", "failure_reason", "updated_at"])
        token = quote.token
        transaction.on_commit(lambda: logging.getLogger("apps.core.alerts").error(
            "Owner alert: honeycomb quote %s could not be priced: %s", token, reason))
    return "failed"


def run_build(quote_id, started: str) -> str:
    """Step 1, on the honeycomb worker: build every part of the piece and store them as one zip, then queue the
    slicing. One retry for a passing error."""
    import io
    import logging

    from PIL import Image

    from apps.core import storage

    from . import tasks
    from .models import HoneycombQuote

    with transaction.atomic():
        quote = _still_pricing(quote_id, started)
        if quote is None:
            return "skipped"
    key, reason = "", ""
    for attempt in range(1, PRICE_ATTEMPTS + 1):
        try:
            with Image.open(io.BytesIO(storage.read_bytes(quote.prepared_key))) as prepared:
                parts, preview, stats = engine.build_parts(prepared.copy(), quote.settings, quote.frame_spec,
                                                           f"HC-{str(quote.token)[:8]}")
            key = storage.put_bytes(_run_key(quote, started, "parts.zip"),
                                    engine.package(parts, preview, stats, quote.frame_spec), "application/zip")
            break
        except Exception as exc:  # noqa: BLE001 - every failure ends on the quote
            reason = f"build: {type(exc).__name__}: {exc}"
            logging.getLogger(__name__).warning("Honeycomb quote %s, build attempt %s failed: %s", quote.token,
                                                attempt, reason)
            if isinstance(exc, (ValueError, DomainError)):
                break
    if not key:
        return _price_failed(quote_id, started, reason)
    with transaction.atomic():
        quote = _still_pricing(quote_id, started)
        if quote is None:
            storage.delete_after_commit(key)  # re-priced or gone meanwhile
            return "skipped"
        quote.stl_zip_key = key
        quote.save(update_fields=["stl_zip_key", "updated_at"])
        transaction.on_commit(lambda: tasks.slice_quote_parts.delay(quote_id, started))
    return "built"


def run_slice_parts(quote_id, started: str) -> str:
    """Step 2, on the slicer worker: slice every part on its own plate with the frame's print profiles (the joiner
    once, counted twice), add up minutes and grams, and fix the final price."""
    import datetime
    import io
    import logging
    import zipfile

    from django.utils import timezone

    from apps.core import storage
    from apps.production.profiles import resolve, version_ids
    from apps.production.slicer import SliceFailed, slice_stl
    from apps.sales.services import quote_price, steps_snapshot

    from .models import HoneycombQuote

    with transaction.atomic():
        quote = _still_pricing(quote_id, started)
        if quote is None:
            return "skipped"
        size = quote.frame
    result, reason, written = None, "", []
    for attempt in range(1, PRICE_ATTEMPTS + 1):
        written = []
        try:
            profiles = resolve("honeycomb", size)
            white, plates = None, 0  # line art (#309): the white parts on the white filament, the rest on the black
            minutes, grams, sliced = 0, Decimal("0"), {}
            with zipfile.ZipFile(io.BytesIO(storage.read_bytes(quote.stl_zip_key))) as archive:
                # a parts file built before #336 may hold a desk stand: it is a product of its own now, not sliced
                names = sorted(n for n in archive.namelist() if n.endswith(".stl") and not n.endswith("_stand.stl"))
                for name in names:
                    if name.endswith("_white.stl"):
                        plates += 1  # one white part per panel, each panel on its own plate
                        white = white or resolve("honeycomb", size, colour="white")
                    part = slice_stl(archive.read(name), profiles=white if name.endswith("_white.stl") else profiles)
                    copies = 2 if name.endswith("_joiner_x2.stl") else 1
                    minutes += part.minutes * copies
                    grams += Decimal(str(part.grams)) * copies
                    key = _run_key(quote, started, f"sliced/{name[:-4]}.gcode.3mf")
                    written.append(storage.put_bytes(key, part.gcode_3mf, "model/3mf"))
                    sliced[name] = key
            if not names:
                raise ValueError("The parts file holds no STL.")
            used = version_ids(profiles)
            if white is not None:  # two colours: the AMS purges and changes filament in the front layers
                purge, extra = _ams(plates)
                grams += purge
                minutes += extra
                used["filament_white"] = white["filament"].pk
            steps = quote_price(grams=grams, minutes=minutes, parts=size)
            price = steps["suggested_price"]
            result = {"final_grams": grams.quantize(Decimal("0.01")), "final_minutes": minutes, "final_price": price,
                      "price_steps": steps_snapshot(steps), "sliced_keys": sliced, "slice_profiles": used}
            break
        except Exception as exc:  # noqa: BLE001 - every failure ends on the quote
            _delete_quiet(*written)
            reason = getattr(exc, "reason", "") or f"{type(exc).__name__}: {exc}"
            reason = f"slice: {reason}"
            logging.getLogger(__name__).warning("Honeycomb quote %s, slice attempt %s failed: %s", quote.token,
                                                attempt, reason)
            if isinstance(exc, (ValueError, DomainError, SliceFailed)):
                break
    if result is None:
        return _price_failed(quote_id, started, reason)
    with transaction.atomic():
        quote = _still_pricing(quote_id, started)
        if quote is None:
            storage.delete_after_commit(*result["sliced_keys"].values())
            return "skipped"
        if quote.design_id is not None:
            # a ready-made design's price, worked out again under the lock: a bill of materials or component cost
            # changed while it sliced is counted (re-pricing skips quotes not priced yet; #320)
            try:
                steps = quote_price(grams=result["final_grams"], minutes=result["final_minutes"], parts=quote.frame)
                result["final_price"], result["price_steps"] = steps["suggested_price"], steps_snapshot(steps)
            except DomainError:
                pass  # the price worked out when it sliced stands
        for field, value in result.items():
            setattr(quote, field, value)
        quote.status = HoneycombQuote.Status.PRICED
        now = timezone.now()
        if quote.est_price and quote.final_price <= quote.est_price * (1 + AUTO_ACCEPT):
            quote.price_accepted_at = now
        # a fresh price gets the full time to order, as lithophane quotes do
        quote.expires_at = max(quote.expires_at, now + datetime.timedelta(hours=_keep_hours()))
        quote.save()
    return "priced"


def accept_price(token) -> dict:
    """The customer accepts the final price (needed when it is more than 10 % above the estimate)."""
    from django.utils import timezone

    from .models import HoneycombQuote

    refresh_quote(token)
    with transaction.atomic():
        quote = _customer_quote(token, lock=True)
        if quote.status != HoneycombQuote.Status.PRICED:
            raise DomainError("wrong_status", f"This quote is {quote.status}; there is no price to accept",
                              {"status": quote.status})
        if quote.price_accepted_at is None:
            quote.price_accepted_at = timezone.now()
            quote.save(update_fields=["price_accepted_at", "updated_at"])
    return read_quote(token)


# ---- staff test slice of a frame (docs/06 "POST /honeycomb/frame-sizes/{id}/test-slice/") -------------------------

def start_test_slice(size: FrameSize):
    """A staff-only quote of the reference portrait at the default settings, priced through the customer chain, so
    the price can be checked before the frame goes on sale. No customer data is involved."""
    import datetime

    from django.utils import timezone

    from apps.core import storage

    from .models import HoneycombQuote

    if problem(size) or not size.orientations():
        raise DomainError("validation_error", "This frame cannot be printed", {"frame": [problem(size) or ""]},
                          status_code=400)
    orient = size.orientations()[0]
    if size.style == FrameSize.Style.LINE:  # the reference portrait's stroke share (no OpenCV in the API)
        art = Decimal(str(engine._area(size.spec(orient)["art_poly"])))
        figures = {"lattice_mm2": None, "wall_mm": None, "black_mm2": LINE_REF_BLACK_SHARE * art}
    else:
        stats = _reference_stats(size, orient)
        figures = {"lattice_mm2": Decimal(str(stats["lattice_mm2"])), "wall_mm": Decimal(str(stats["wall_mm"]))}
    now = timezone.now()
    folder = None
    try:
        with transaction.atomic():
            quote = HoneycombQuote.objects.create(is_test=True, consent_at=now, status=HoneycombQuote.Status.READY,
                                                  expires_at=now + datetime.timedelta(hours=_keep_hours()))
            folder = _quote_folder(quote)
            quote.prepared_key = storage.put_bytes(_quote_key(quote, "checked/prepared.png"),
                                                   REFERENCE.read_bytes(), "image/png")
            quote.save(update_fields=["prepared_key", "updated_at"])
            _start_pricing(quote, size, {"orient": orient, "style": size.style}, **figures)
    except Exception:
        if folder:  # the row rolled back: its file must not stay behind
            storage.delete_folder(folder)
        raise
    return quote


def last_test(size: FrameSize) -> dict | None:
    """The frame's latest test slice for staff: state, figures, the profiles it used and a 5-minute link to the
    parts zip."""
    from apps.core import storage
    from apps.production.models import SlicerProfileVersion

    from .models import HoneycombQuote

    quote = HoneycombQuote.objects.filter(frame=size, is_test=True, design__isnull=True).order_by("-id").first()
    if quote is None:
        return None
    quote = refresh_quote(quote.token, include_tests=True)
    ids = [pk for pk in (quote.slice_profiles or {}).values() if isinstance(pk, int)]
    found = SlicerProfileVersion.objects.select_related("profile").in_bulk(ids)
    text = lambda v: None if v is None else str(v)  # noqa: E731
    answer = {"token": str(quote.token), "status": quote.status, "orient": (quote.settings or {}).get("orient"),
              "est_price": text(quote.est_price), "final_price": text(quote.final_price),
              "final_minutes": quote.final_minutes, "final_grams": text(quote.final_grams),
              "slice_profiles": [{"kind": k, "name": found[pk].profile.name, "number": found[pk].number}
                                 for k, pk in (quote.slice_profiles or {}).items() if pk in found],
              "zip_url": storage.download_url(quote.stl_zip_key, 300) if quote.stl_zip_key else None,
              "failure_reason": quote.failure_reason.removeprefix(PRICE_FAILED), "created_at": quote.created_at}
    return answer


# ---- units: a paid honeycomb item becomes pieces to print (docs/05 "honeycomb_unit"; #249) -----------------------

UNIT_PREFIX = "HC-"


def next_unit_code() -> str:
    """HC-0001 and up: one more than the highest code so far (re-read on every retry, so no gaps)."""
    from django.db.models import IntegerField, Max
    from django.db.models.functions import Cast, Substr

    from .models import HoneycombUnit

    highest = (HoneycombUnit.objects.filter(unit_code__regex=r"^HC-[0-9]+$")
               .annotate(n=Cast(Substr("unit_code", len(UNIT_PREFIX) + 1), IntegerField()))
               .aggregate(m=Max("n"))["m"])
    return f"{UNIT_PREFIX}{(highest or 0) + 1:04d}"


def _unit_copy(unit, name: str, key: str, content_type: str) -> str:
    from apps.core import storage

    return storage.put_bytes(f"honeycomb/{unit.unit_code}/{name}", storage.read_bytes(key), content_type)


@transaction.atomic
def create_units(*, actor, order_item, retries=5) -> list:
    """One unit per qty. A web item's unit (`honeycomb_quote` set) gets its own copies of the photo, the prepared
    image and the client preview, and takes over the quote's parts and sliced files, so a paid order is `built`
    and ready to print. The quote's own files are deleted once this commits (a rollback keeps them)."""
    from django.utils import timezone

    from apps.core import storage

    from .models import HoneycombUnit

    quote = order_item.honeycomb_quote
    units, written = [], []
    # an item that already has its units (an imported order paid or confirmed later, #252) gets no more
    have = order_item.honeycomb_units.exclude(status=HoneycombUnit.Status.CANCELLED).count()
    if have >= order_item.qty:
        return []
    try:
        for _ in range(order_item.qty - have):
            for _attempt in range(retries):
                try:
                    with transaction.atomic():  # savepoint: a clash rolls back only this attempt
                        unit = HoneycombUnit.objects.create(order_item=order_item, unit_code=next_unit_code())
                    break
                except IntegrityError:
                    continue
            else:
                raise DomainError("unit_code_unavailable", "Could not issue a honeycomb unit code, please retry")
            if quote is not None:
                # a code issued again after a rolled-back confirm may have left that attempt's copies: never mix
                # another customer's files into this unit's folder
                storage.delete_folder(f"honeycomb/{unit.unit_code}")
                if not quote.photo_key or not quote.prepared_key:
                    raise DomainError("quote_photo_missing",
                                      f"The photo of honeycomb quote {quote.token} is gone; ask the customer again",
                                      {"quote": str(quote.token)})
                unit.quote, unit.consent_at = quote, quote.consent_at or timezone.now()
                unit.frame_spec, unit.settings = dict(quote.frame_spec or {}), dict(quote.settings or {})
                unit.slice_profiles = dict(quote.slice_profiles or {})
                ext = quote.photo_key.rsplit(".", 1)[-1].lower()
                written.append(unit_photo := _unit_copy(unit, f"photo.{ext}", quote.photo_key, _content_type(ext)))
                unit.photo_key = unit_photo
                written.append(prepared_key := _unit_copy(unit, "prepared.png", quote.prepared_key, "image/png"))
                unit.prepared_key = prepared_key
                if quote.client_preview_key and storage.exists(quote.client_preview_key):
                    written.append(client := _unit_copy(unit, "client-preview.png", quote.client_preview_key,
                                                        "image/png"))
                    unit.client_preview_key = client
                if quote.stl_zip_key:
                    written.append(zip_key := _unit_copy(unit, f"{unit.unit_code}.zip", quote.stl_zip_key,
                                                         "application/zip"))
                    unit.stl_zip_key = zip_key
                    sliced = {}
                    for name, key in (quote.sliced_keys or {}).items():
                        written.append(part := _unit_copy(unit, f"sliced/{name[:-4]}.gcode.3mf", key, "model/3mf"))
                        sliced[name] = part
                    unit.sliced_keys = sliced
                    unit.status = HoneycombUnit.Status.BUILT
                unit.save()
            units.append(unit)
    except Exception:
        for key in written:  # no row will point at them: never leave a customer's photo behind
            try:
                storage.delete(key)
            except Exception:  # noqa: BLE001
                pass
        raise
    if quote is not None:
        _hand_over(quote)
    for unit in units:
        after = {"unit_code": unit.unit_code, "order_item": order_item.pk, "status": unit.status}
        if quote is not None:
            after |= {"via": "store", "quote": str(quote.token)}
        audit.log(actor, "create", "honeycomb_honeycombunit", unit.pk, after=after)
    return units


def _hand_over(quote) -> None:
    """The units hold copies of everything now: the quote lets go of its files (deleted after commit)."""
    import logging

    from apps.core import storage

    folder = _quote_folder(quote)
    for field in QUOTE_KEY_FIELDS:
        setattr(quote, field, "")
    quote.sliced_keys = {}
    quote.save(update_fields=[*QUOTE_KEY_FIELDS, "sliced_keys", "updated_at"])

    def delete():
        try:
            storage.delete_folder(folder)
        except Exception:  # noqa: BLE001 - the purge finds nothing to do then; tell the Owner
            logging.getLogger("apps.core.alerts").exception(
                "Owner alert: could not delete honeycomb quote files under %s", folder)
    transaction.on_commit(delete)


# ---- checkout (store.services.place_store_order; #249) -----------------------------------------------------------

def lock_for_order(token):
    """The customer's quote, locked for checkout (404 for an unknown or staff test token)."""
    return _customer_quote(token, lock=True)


def seal_client_preview(quote) -> None:
    """The canvas the customer saw, PUT to its link at pricing: kept with the order if it is a real PNG of at most
    3 MB (read capped, as the photo), dropped otherwise. The caller holds the quote's lock."""
    from apps.core import storage

    key = quote.client_preview_key
    if not key or not storage.exists(key):
        quote.client_preview_key = ""
    else:
        data = storage.read_head(key, MAX_PREVIEW_BYTES + 1)
        storage.delete_after_commit(key)
        if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) <= MAX_PREVIEW_BYTES:
            quote.client_preview_key = storage.put_bytes(_quote_key(quote, "checked/client-preview.png"), data,
                                                         "image/png")
        else:
            quote.client_preview_key = ""
    quote.save(update_fields=["client_preview_key", "updated_at"])


# ---- staff: units (docs/06 "/honeycomb/units/"; #250) -----------------------------------------------------------

UNIT_STEPS = {"built": {"printing"}, "printing": {"done", "built"}}  # cancelled comes only from the order
UNIT_LINK_SECONDS = 300


def unit_files(unit) -> dict:
    """5-minute links to the unit's files (never the keys); null where a file is missing or deleted."""
    from apps.core import storage

    link = lambda key: storage.download_url(key, UNIT_LINK_SECONDS) if key else None  # noqa: E731
    return {"photo": link(unit.photo_key), "prepared": link(unit.prepared_key),
            "client_preview": link(unit.client_preview_key), "final_preview": link(unit.final_preview_key),
            "zip": link(unit.stl_zip_key),
            "sliced": [{"part": name, "url": link(key)} for name, key in sorted((unit.sliced_keys or {}).items())]}


def _locked_unit(unit_id):
    """Lock the unit's order, then the unit: always order before unit, as cancel_order does, so they cannot
    deadlock. The unit's order_item.order is the locked row."""
    from apps.sales import services as sales

    from .models import HoneycombUnit

    order_id = HoneycombUnit.objects.filter(pk=unit_id).values_list("order_item__order_id", flat=True).first()
    if order_id is None:
        raise NotFound("Honeycomb unit not found.")
    order = sales._lock_order(order_id)
    unit = HoneycombUnit.objects.select_for_update(of=("self",)).select_related("order_item", "batch").get(pk=unit_id)
    unit.order_item.order = order
    return unit


@transaction.atomic
def set_unit_status(*, actor, unit_id, status: str):
    """Move a unit along: built -> printing -> done (printing -> built undoes a mistake). Done may make the order
    ready (sales.refresh_order_status)."""
    from apps.sales import services as sales

    unit = _locked_unit(unit_id)
    # a piece that went on a plate is printed through batches from then on: a rejected one waits for a new
    # plate, so its old batch's counts and costs stay true
    _refuse_batched(unit)
    if status not in UNIT_STEPS.get(unit.status, set()):
        raise DomainError("wrong_status", f"A {unit.status} unit cannot become {status}",
                          {"status": unit.status, "to": status})
    before = unit.status
    unit.status = status
    unit.save(update_fields=["status", "updated_at"])
    audit.log(actor, "update", "honeycomb_honeycombunit", unit.pk, {"status": before}, {"status": status})
    if status == "done":
        sales.refresh_order_status(unit.order_item.order, actor)  # locked with the unit
    return unit


def _printing_plate(batch) -> bool:
    """A plate whose printing has begun: in progress, or planned with a run (one cancelled, say) on it."""
    return batch is not None and (batch.status == "in_progress" or (batch.status == "planned" and batch.runs.exists()))


def _refuse_batched(unit, printing_only=False):
    batch = unit.batch
    if batch is None or (printing_only and not _printing_plate(batch)):
        return
    raise DomainError("unit_in_batch", f"{unit.unit_code} is printed through batch {batch.batch_no}; it moves "
                      "with its batch", {"unit": unit.unit_code, "batch": batch.batch_no})


def start_rebuild(*, actor, unit_id):
    """Queue a fresh build of the unit's print files from its own prepared image (the honeycomb worker)."""
    from . import tasks

    with transaction.atomic():
        unit = _locked_unit(unit_id)
        if unit.status not in ("awaiting_build", "built"):
            raise DomainError("wrong_status", f"A {unit.status} unit is not rebuilt", {"status": unit.status})
        _refuse_batched(unit, printing_only=True)  # a plate not yet printing takes the new files
        if unit.photo_deleted_at:
            raise DomainError("photo_deleted", "This unit's photo is no longer kept; it cannot be rebuilt",
                              {"unit": unit.unit_code})
        if not unit.prepared_key or not unit.frame_spec:
            raise DomainError("no_prepared_image", "This unit has no prepared image or frame to build from",
                              {"unit": unit.unit_code})
        audit.log(actor, "update", "honeycomb_honeycombunit", unit.pk, None, {"rebuild": "queued"})
        transaction.on_commit(lambda: tasks.build_unit.delay(unit.pk))
    return unit


def run_build_unit(unit_id) -> str:
    """Build the parts zip, the print preview and the stats for a unit (honeycomb worker). Each build writes into
    its own folder, so the unit's current files are untouched until the new ones are saved on it; then the old zip,
    preview and sliced files go (after commit). A failure or a skip deletes the new files and keeps the unit as it
    was; a failure says why in build_stats."""
    import io
    import logging

    from django.utils import timezone
    from PIL import Image

    from apps.core import storage

    from .models import HoneycombUnit

    unit = HoneycombUnit.objects.filter(pk=unit_id).first()
    if unit is None or unit.photo_deleted_at or not unit.prepared_key:
        return "skipped"
    folder = f"honeycomb/{unit.unit_code}/build-{timezone.now():%Y%m%d%H%M%S%f}"
    written = []
    try:
        with Image.open(io.BytesIO(storage.read_bytes(unit.prepared_key))) as prepared:
            parts, preview, stats = engine.build_parts(prepared.copy(), unit.settings, unit.frame_spec,
                                                       unit.unit_code)
        zip_key = storage.put_bytes(f"{folder}/{unit.unit_code}.zip",
                                    engine.package(parts, preview, stats, unit.frame_spec), "application/zip")
        written.append(zip_key)
        buf = io.BytesIO()
        preview.save(buf, "PNG")
        written.append(storage.put_bytes(f"{folder}/final-preview.png", buf.getvalue(), "image/png"))
        preview_key = written[-1]
    except Exception as exc:  # noqa: BLE001 - recorded on the unit and told to the Owner
        reason = f"{type(exc).__name__}: {exc}"[:500]
        _drop(written)
        with transaction.atomic():
            locked = _locked_unit(unit_id)
            locked.build_stats = {**(locked.build_stats or {}), "error": reason, "failed_at": timezone.now().isoformat()}
            locked.save(update_fields=["build_stats", "updated_at"])
        logging.getLogger("apps.core.alerts").error("Owner alert: honeycomb unit %s could not be built: %s",
                                                    unit.unit_code, reason)
        return "failed"
    with transaction.atomic():
        locked = _locked_unit(unit_id)
        if locked.status not in ("awaiting_build", "built") or locked.photo_deleted_at or _printing_plate(locked.batch):
            transaction.on_commit(lambda: _drop(written))
            return "skipped"  # printing, cancelled, purged or planned meanwhile: leave it be
        old = [k for k in (locked.stl_zip_key, locked.final_preview_key, *(locked.sliced_keys or {}).values())
               if k and k not in written]
        storage.delete_after_commit(*old)
        locked.stl_zip_key, locked.final_preview_key = zip_key, preview_key
        locked.build_stats = {**{k: v for k, v in stats.items() if k != "settings"},
                              "built_at": timezone.now().isoformat()}
        locked.sliced_keys, locked.slice_profiles, locked.status = {}, {}, "built"
        locked.save(update_fields=["stl_zip_key", "final_preview_key", "build_stats", "sliced_keys",
                                   "slice_profiles", "status", "updated_at"])
        from apps.production.services import auto_plan_item

        auto_plan_item(locked.order_item, [locked.pk])  # a built piece is ready for a plate
    return "built"


def _drop(keys):
    """Delete files a build wrote but no unit uses; a storage error is logged, never raised."""
    import logging

    from apps.core import storage

    for key in keys:
        try:
            storage.delete(key)
        except Exception:  # noqa: BLE001 - a leftover file is cleaned by the photo purge (whole folder)
            logging.getLogger(__name__).warning("could not delete %s", key, exc_info=True)


def purge_unit_photos(now=None) -> dict:
    """Nightly: a unit's photo and every file made from it (prepared image, previews, print files) are deleted
    once its order's time is up, by the lithophane rule (fulfilment.photo_clock and the return window):
    cancelled orders at once. Each unit has its own transaction; a storage failure is alerted and retried."""
    import logging

    from django.utils import timezone

    from apps.core import storage
    from apps.fulfilment.services import _photo_due, _retention_window

    def due(unit) -> bool:
        if _photo_due(unit, now, window):
            return True
        # an imported order already shipped or delivered in the old app has no shipment here, so the photo clock
        # never starts: its window counts from the import
        order = unit.order_item.order
        return (bool(unit.legacy_number) and order.status in ("shipped", "delivered")
                and not order.shipments.exists() and unit.created_at + window <= now)

    from .models import HoneycombUnit

    now = now or timezone.now()
    window = _retention_window()
    candidates = (HoneycombUnit.objects.filter(photo_deleted_at__isnull=True)
                  .select_related("order_item__order").prefetch_related("order_item__order__shipments__events")
                  .order_by("id"))
    purged, failed = 0, []
    for unit in candidates:
        if not due(unit):
            continue
        try:
            with transaction.atomic():
                locked = _locked_unit(unit.pk)
                if locked.photo_deleted_at or not due(locked):  # checked again under the lock
                    continue
                storage.delete_folder(f"honeycomb/{locked.unit_code}")
                for field in ("photo_key", "prepared_key", "client_preview_key", "final_preview_key", "stl_zip_key"):
                    setattr(locked, field, "")
                locked.sliced_keys, locked.photo_deleted_at = {}, now
                locked.save()
                audit.log(None, "delete", "honeycomb_unit_files", locked.pk, None, {"unit_code": locked.unit_code})
                purged += 1
        except Exception as exc:  # noqa: BLE001 - one unit's storage trouble must not stop the others
            failed.append(f"{unit.unit_code}: {type(exc).__name__}: {exc}")
    if failed:
        logging.getLogger("apps.core.alerts").error(
            "Owner alert: %d honeycomb unit photo(s) could not be deleted: %s", len(failed), "; ".join(failed))
    return {"purged": purged, "failed": len(failed)}


# ---- ready-made designs (docs/honeycomb.md "Ready-made designs"; docs/06 "/honeycomb/designs/"; #298) ----------

DESIGN_FIELDS = ("name", "description", "orient", "settings", "published", "featured", "sort", "active")
DESIGN_LINK_SECONDS = 300
DESIGN_QUOTE_YEARS = 100  # a design's pricing quote never expires: it is replaced when the design is priced again


def _design_folder(design) -> str:
    return f"catalog/honeycomb-designs/{design.pk}"


def _design_snapshot(design) -> dict:
    return {f: getattr(design, f) for f in DESIGN_FIELDS}


def _locked_design(design_id):
    from .models import HoneycombDesign

    design = HoneycombDesign.objects.select_for_update().filter(pk=design_id).first()
    if design is None:
        raise NotFound("Design not found.")
    return design


def _clean_design_settings(raw) -> dict:
    """The engine settings a design is built with; the frame and orientation are the design's own fields."""
    if raw is not None and not isinstance(raw, dict):
        raise _invalid({"settings": ["Must be an object."]})
    cleaned = engine.clean_settings(raw or {})
    if cleaned["style"] not in DESIGN_STYLES:
        raise _invalid({"settings": [f"Style must be one of: {', '.join(DESIGN_STYLES)}."]})
    cleaned.pop("frame", None)
    cleaned.pop("orient", None)
    return cleaned


def _offered(design, frame) -> bool:
    """A design is sold at the active frames of its own product (#327) that the store can offer."""
    style = engine.clean_settings(design.settings or {})["style"]
    return (frame.active and frame.style == style and not offer_problem(frame)
            and design.orient in frame.orientations())


def _price_state(row) -> tuple[str, Decimal | None, str]:
    """(status, the sliced price, reason) of a design at one frame, from its pricing quote."""
    from .models import HoneycombQuote

    S = HoneycombQuote.Status
    quote = row.quote
    if quote is None:
        return "failed", None, row.failure_reason or "Not priced."
    if quote.status == S.PRICED:
        return "priced", quote.final_price, ""
    if quote.status == S.PRICING:
        return "pricing", None, ""
    return "failed", None, quote.failure_reason.removeprefix(PRICE_FAILED) or f"The pricing quote is {quote.status}."


def _sellable(design) -> list:
    """The frames a design is on sale at: offered, priced; each (row, price) with the Owner's price first."""
    out = []
    for row in design.prices.select_related("frame", "quote", "stock_product").order_by("frame__sort_order",
                                                                                       "frame_id"):
        status, price, _ = _price_state(row)
        if status == "priced" and _offered(design, row.frame):
            out.append((row, row.price_override if row.price_override is not None else price))
    return out


def create_design(*, actor, name, description="", orient="portrait", settings=None):
    from .models import HoneycombDesign

    design = HoneycombDesign(name=_clean_text(name, "name"), description=" ".join((description or "").split()),
                             orient=orient, settings=_clean_design_settings(settings))
    design.save()
    audit.log(actor, "create", "honeycomb_design", design.pk, None, _design_snapshot(design))
    return design


@transaction.atomic
def update_design(*, actor, design_id, **changes):
    """Edit a design. On sale needs it prepared and priced at a frame (400 design_not_ready); the home page needs
    it on sale (400 feature_needs_publish), and taking it off sale takes it off the home page. A new orientation
    or new settings price it again."""
    design = _locked_design(design_id)
    before = _design_snapshot(design)
    if "name" in changes:
        changes["name"] = _clean_text(changes["name"], "name")
    if "description" in changes:
        changes["description"] = " ".join((changes["description"] or "").split())
    if "settings" in changes:
        changes["settings"] = _clean_design_settings(changes["settings"])
    for field, value in changes.items():
        if field in DESIGN_FIELDS:
            setattr(design, field, value)
    reprice = design.orient != before["orient"] or design.settings != before["settings"]
    if not design.published or not design.active:
        design.featured = False
        design.published = design.published and design.active
    if changes.get("featured") and not design.published:
        raise DomainError("feature_needs_publish", "Put the design on sale before showing it on the home page.",
                          {"featured": ["Put it on sale first."]}, status_code=400)
    if design.published and not before["published"]:
        if design.status != design.Status.READY or reprice or not _sellable(design):
            raise DomainError("design_not_ready", "The design is not priced at any frame yet.",
                              {"published": ["Wait until it is prepared and priced at a frame."]}, status_code=400)
    if reprice:
        design.published = design.featured = False  # its prices are being worked out again
    design.save()
    if reprice:
        _unlink_design_stock(actor, design)
    if reprice and design.status == design.Status.READY:
        price_design(design, clear_overrides=True)
    after = _design_snapshot(design)
    changed = [k for k in after if before[k] != after[k]]
    if changed:
        audit.log(actor, "update", "honeycomb_design", design.pk, {k: before[k] for k in changed},
                  {k: after[k] for k in changed})
    return design


def _clean_text(value, field) -> str:
    value = " ".join(unicodedata.normalize("NFC", value or "").split())
    if not value:
        raise _invalid({field: ["This field may not be blank."]})
    return value


@transaction.atomic
def start_design_art(*, actor, design_id, content_type) -> tuple:
    """New artwork, step 1: a fresh pending key and a signed link to PUT the file to; the current art stays."""
    import secrets

    from apps.core import storage

    if content_type not in UPLOAD_TYPES:
        raise _invalid({"content_type": [f"Must be one of {', '.join(sorted(UPLOAD_TYPES))}."]})
    design = _locked_design(design_id)
    storage.delete_after_commit(design.art_pending_key)
    design.art_pending_key = f"{_design_folder(design)}/art-{secrets.token_hex(8)}.{UPLOAD_TYPES[content_type]}"
    design.save(update_fields=["art_pending_key", "updated_at"])
    audit.log(actor, "update", "honeycomb_design", design.pk, {}, {"art": "upload started"})
    return design, storage.upload_url(design.art_pending_key, content_type)


@transaction.atomic
def confirm_design_art(*, actor, design_id):
    """Step 2: the uploaded file becomes the art and is prepared on the honeycomb worker, then priced. The design
    leaves the store until then (its prices belonged to the old art)."""
    from apps.core import storage

    from . import tasks

    design = _locked_design(design_id)
    if not design.art_pending_key:
        raise DomainError("no_pending_image", "Ask for an upload link first.", {})
    if not storage.exists(design.art_pending_key):
        raise DomainError("image_missing", "The new artwork has not arrived; upload it again.", {})
    storage.delete_after_commit(design.art_key, design.prepared_key)
    design.art_key, design.art_pending_key, design.prepared_key = design.art_pending_key, "", ""
    design.status, design.failure_reason, design.prepare_started_at = design.Status.PREPARING, "", None
    design.prepare_request += 1
    design.published = design.featured = False
    design.save()
    _unlink_design_stock(actor, design)
    audit.log(actor, "update", "honeycomb_design", design.pk, {}, {"art": "replaced", "status": "preparing"})
    pk, request = design.pk, design.prepare_request
    transaction.on_commit(lambda: tasks.prepare_design.delay(pk, request))
    return design


def run_prepare_design(design_id, request: int) -> str:
    """The honeycomb worker: cut the subject out of the art like a customer photo, then price every frame. A run
    of older art (the request number moved on) drops what it made."""
    import io
    import logging

    from django.utils import timezone

    from apps.core import storage

    from .models import HoneycombDesign

    S = HoneycombDesign.Status
    with transaction.atomic():
        design = HoneycombDesign.objects.select_for_update().filter(pk=design_id).first()
        if design is None or design.status != S.PREPARING or design.prepare_request != request:
            return "skipped"
        design.prepare_started_at = timezone.now()
        design.save(update_fields=["prepare_started_at", "updated_at"])
    key, reason = "", ""
    for attempt in range(1, PREPARE_ATTEMPTS + 1):
        try:
            prepared = engine.prepare(_open_photo(storage.read_bytes(design.art_key)))
            buf = io.BytesIO()
            prepared.save(buf, "PNG")
            key = storage.put_bytes(f"{_design_folder(design)}/prepared-{request}.png", buf.getvalue(), "image/png")
            break
        except Exception as exc:  # noqa: BLE001 - every failure ends on the design
            reason = f"{type(exc).__name__}: {exc}"
            logging.getLogger(__name__).warning("Honeycomb design %s, prepare attempt %s failed: %s", design_id,
                                                attempt, reason)
            if isinstance(exc, ValueError):
                break
    with transaction.atomic():
        design = HoneycombDesign.objects.select_for_update().get(pk=design_id)
        if design.status != S.PREPARING or design.prepare_request != request:
            if key:
                storage.delete_after_commit(key)
            return "skipped"
        if not key:
            design.status, design.failure_reason = S.FAILED, (reason or "Unknown error.")[:500]
            design.published = design.featured = False
            design.save(update_fields=["status", "published", "featured", "failure_reason", "updated_at"])
            return "failed"
        design.prepared_key, design.status = key, S.READY
        design.save(update_fields=["prepared_key", "status", "updated_at"])
    # priced in its own transaction: the design is ready whatever happens to the prices
    with transaction.atomic():
        design = HoneycombDesign.objects.select_for_update().get(pk=design_id)
        if design.status != S.READY or design.prepare_request != request:
            return "skipped"
        try:
            with transaction.atomic():
                price_design(design, clear_overrides=True)
        except Exception as exc:  # noqa: BLE001 - say why on the design instead of leaving it half done
            logging.getLogger(__name__).exception("Honeycomb design %s could not be priced", design_id)
            design.status, design.published, design.featured = S.FAILED, False, False
            design.failure_reason = f"Prepared, but pricing could not start: {type(exc).__name__}: {exc}"[:500]
            design.save(update_fields=["status", "published", "featured", "failure_reason", "updated_at"])
            return "failed"
    return "ready"


def refresh_design(design):
    """A design stuck preparing (the worker died, or never ran) fails on read, so staff see why."""
    import datetime

    from django.utils import timezone

    from .models import HoneycombDesign

    if design.status != HoneycombDesign.Status.PREPARING:
        return design
    now = timezone.now()
    started = design.prepare_started_at
    stuck = (started and started < now - datetime.timedelta(minutes=PREPARE_STUCK_MINUTES)) or (
        not started and design.updated_at < now - datetime.timedelta(hours=PREPARE_QUEUE_HOURS))
    if stuck:
        with transaction.atomic():
            locked = _locked_design(design.pk)
            if locked.status == HoneycombDesign.Status.PREPARING and locked.prepare_request == design.prepare_request:
                locked.status, locked.published, locked.featured = HoneycombDesign.Status.FAILED, False, False
                locked.failure_reason = "The artwork was not prepared in time: is the honeycomb worker running?"
                locked.save(update_fields=["status", "published", "featured", "failure_reason", "updated_at"])
            return locked
    return design


def price_design(design, *, clear_overrides=False) -> list:
    """Price a prepared design at every frame that offers its orientation, through the customer chain (build, then
    slice) on a staff quote per frame. A frame priced before gets a fresh quote; the old one and its files go (a
    frame whose new quote cannot start keeps the old one, and says why). A frame not offered now loses its old
    quote, so it can never sell files of older art, orientation or settings when it is offered again. With
    `clear_overrides` (new art, orientation or settings) the Owner's prices go too: they were set for other files.
    The caller holds the design's lock."""
    import datetime
    import io
    import logging

    from django.utils import timezone
    from PIL import Image

    from apps.core import storage

    from .models import HoneycombDesignPrice, HoneycombQuote

    def drop(quote):
        folder = _quote_folder(quote)
        transaction.on_commit(lambda: storage.delete_folder(folder))
        quote.delete()

    prepared = storage.read_bytes(design.prepared_key)
    settings = {**(design.settings or {}), "orient": design.orient}
    offered = [f for f in FrameSize.objects.filter(active=True).order_by("sort_order", "id") if _offered(design, f)]
    for row in HoneycombDesignPrice.objects.select_for_update().filter(design=design).exclude(
            frame__in=offered):
        old = row.quote
        row.quote, row.failure_reason = None, "Not offered in this orientation when the design was last priced."
        if clear_overrides:
            row.price_override = None
        row.save(update_fields=["quote", "failure_reason", "price_override", "updated_at"])
        if old is not None:
            drop(old)
    rows = []
    for frame in offered:
        row, _ = HoneycombDesignPrice.objects.select_for_update().get_or_create(design=design, frame=frame)
        if clear_overrides:
            row.price_override = None
        old = row.quote
        now = timezone.now()
        quote, written = None, None
        try:
            with transaction.atomic():
                quote = HoneycombQuote.objects.create(
                    is_test=True, design=design, consent_at=now, status=HoneycombQuote.Status.READY,
                    expires_at=now + datetime.timedelta(days=365 * DESIGN_QUOTE_YEARS))
                written = storage.put_bytes(_quote_key(quote, "checked/prepared.png"), prepared, "image/png")
                quote.prepared_key = written
                quote.save(update_fields=["prepared_key", "updated_at"])
                spec = frame.spec(design.orient)
                if engine.clean_settings(settings)["style"] == "line":
                    # an estimate only (the sliced price is the design's): the API has no OpenCV for the strokes
                    art = Decimal(str(engine._area(spec["art_poly"])))
                    _start_pricing(quote, frame, settings, lattice_mm2=None, wall_mm=None,
                                   black_mm2=LINE_REF_BLACK_SHARE * art)
                else:
                    with Image.open(io.BytesIO(prepared)) as image:
                        stats = engine.cell_stats(engine.make_cells(image.copy(), engine.clean_settings(settings),
                                                                    spec), spec)
                    _start_pricing(quote, frame, settings, lattice_mm2=Decimal(str(stats["lattice_mm2"])),
                                   wall_mm=Decimal(str(stats["wall_mm"])))
            row.quote, row.failure_reason = quote, ""
            if old is not None:
                drop(old)
        except Exception as exc:  # noqa: BLE001 - one frame that cannot be priced must not stop the others
            if written:
                _delete_quiet(written)
            reason = getattr(exc, "detail", None) or f"{type(exc).__name__}: {exc}"
            logging.getLogger(__name__).warning("Honeycomb design %s at frame %s: %s", design.pk, frame.pk, reason)
            if clear_overrides and old is not None:
                # new art, orientation or settings: the old files are not this design any more
                row.quote = None
                drop(old)
                old = None
            # a re-price that cannot start keeps the old price, and says why
            row.failure_reason = f"Could not price again: {reason}"[:500] if old is not None else str(reason)[:500]
        row.save(update_fields=["quote", "failure_reason", "price_override", "updated_at"])
        rows.append(row)
    return rows


@transaction.atomic
def reprice_design(*, actor, design_id) -> list:
    """Staff: work every frame's price out again (after a frame, profile or pricing setting changed)."""
    design = _locked_design(design_id)
    if design.status != design.Status.READY:
        raise DomainError("wrong_status", f"This design is {design.status}; it can be priced once it is ready",
                          {"status": design.status})
    was = {"published": design.published, "featured": design.featured}
    design.published = design.featured = False  # off sale until the new prices are in; put it back then
    design.save(update_fields=["published", "featured", "updated_at"])
    rows = price_design(design)
    audit.log(actor, "update", "honeycomb_design", design.pk, was,
              {"prices": "started", "published": False, "featured": False})
    return rows


def design_prices(design) -> list[dict]:
    """Staff: the design at each frame: state, the sliced price, the Owner's price, the price sold at, a 5-minute
    link to the parts zip, and why it failed; its stock product and the frame's desk stand for the design's
    orientation, each with what is available (#361)."""
    from apps.core import storage
    from apps.inventory.services import available_by_product

    rows = list(design.prices.select_related("frame", "quote", "stock_product", "frame__stand_portrait",
                                             "frame__stand_landscape").order_by("frame__sort_order", "frame_id"))
    stand_of = {row.pk: getattr(row.frame, "stand_portrait" if design.orient == "portrait" else "stand_landscape")
                for row in rows}
    available = available_by_product({p.pk for p in [r.stock_product for r in rows] + list(stand_of.values()) if p})

    def stock(product):
        if product is None:
            return None
        return {"product": product.pk, "sku": product.sku, "available": available.get(product.pk, 0)}

    out = []
    for row in rows:
        if row.quote is not None:
            row.quote = refresh_quote(row.quote.token, include_tests=True)  # a stuck price fails here
        status, price, reason = _price_state(row)
        offered = _offered(design, row.frame)
        out.append({"frame": {"id": row.frame_id, "name": row.frame.name, "shape": row.frame.shape,
                              "offered": offered},
                    "status": status, "suggested_price": _money(price), "price_override": _money(row.price_override),
                    "price": _money(row.price_override if row.price_override is not None else price)
                    if status == "priced" else None,
                    "zip_url": storage.download_url(row.quote.stl_zip_key, DESIGN_LINK_SECONDS)
                    if row.quote is not None and row.quote.stl_zip_key else None,
                    "failure_reason": reason or row.failure_reason,
                    "stock": stock(row.stock_product), "stand": stock(stand_of[row.pk])})
    return out


@transaction.atomic
def set_design_price(*, actor, design_id, frame_id, price_override):
    from .models import HoneycombDesignPrice

    _locked_design(design_id)
    row = HoneycombDesignPrice.objects.select_for_update().filter(design_id=design_id, frame_id=frame_id).first()
    if row is None:
        raise NotFound("This design has no price at that frame.")
    before = {"price_override": _money(row.price_override)}
    row.price_override = price_override
    row.save(update_fields=["price_override", "updated_at"])
    audit.log(actor, "update", "honeycomb_design_price", row.pk, before, {"price_override": _money(price_override)})
    return row


# ---- ready-made designs in stock (#361) -------------------------------------------------------------------------

def _unlink_frame_design_stock(actor, size) -> None:
    """A frame's new geometry: the designs printed ahead for it no longer match it (#361). Their stock stays."""
    from .models import HoneycombDesignPrice

    for row in HoneycombDesignPrice.objects.select_for_update().filter(frame=size, stock_product__isnull=False):
        audit.log(actor, "update", "honeycomb_design_price", row.pk, {"stock_product": row.stock_product_id},
                  {"stock_product": None, "why": "new frame size"})
        row.stock_product = None
        row.save(update_fields=["stock_product", "updated_at"])


def _unlink_design_stock(actor, design) -> None:
    """New art, orientation or settings: the pieces printed ahead are not this design any more. Their products keep
    their stock (sell them off from the panel); Make stock product makes fresh ones. The caller holds the lock."""
    from .models import HoneycombDesignPrice

    for row in HoneycombDesignPrice.objects.select_for_update().filter(design=design, stock_product__isnull=False):
        audit.log(actor, "update", "honeycomb_design_price", row.pk, {"stock_product": row.stock_product_id},
                  {"stock_product": None, "why": "new art, orientation or settings"})
        row.stock_product = None
        row.save(update_fields=["stock_product", "updated_at"])


@transaction.atomic
def make_design_stock(*, actor, design_id, frame_id):
    """The design in one frame as a batch-tracked product, to print ahead and sell from stock (#361): "<design> –
    <frame> frame", category honeycomb, with the priced piece's grams and minutes, linked to the design's row. Made
    once: a linked row answers its product. 400 unless the design is priced and offered at that frame."""
    from apps.catalog.models import Product

    from .models import HoneycombDesignPrice

    design = _locked_design(design_id)
    # only the row is locked: the quote is a nullable join, which PostgreSQL cannot lock
    row = (HoneycombDesignPrice.objects.select_for_update(of=("self",)).select_related("frame", "quote")
           .filter(design=design, frame_id=frame_id).first())
    if row is None:
        raise NotFound("This design has no price at that frame.")
    if row.stock_product_id:
        return row.stock_product
    status, _, _ = _price_state(row)
    if design.status != design.Status.READY or status != "priced" or not _offered(design, row.frame):
        raise _invalid({"frame": ["Price the design at this frame first."]})
    base = sku = f"HCD-{design.pk}-{row.frame_id}"
    n = 1
    while Product.objects.filter(sku=sku).exists():  # made before and unlinked since: a fresh one
        n += 1
        sku = f"{base}-{n}"
    style = engine.clean_settings(design.settings or {})["style"]
    product = Product.objects.create(
        sku=sku, name=f"{design.name} – {row.frame.name} frame"[:160], category=Product.Category.HONEYCOMB,
        tracking_level=Product.Tracking.BATCH, units_per_plate=1,
        weight_g=row.quote.final_grams or 0, print_minutes=row.quote.final_minutes or 0,
        specs=[{"label": "Design", "value": design.name[:80]}, {"label": "Frame", "value": row.frame.name[:80]},
               {"label": "Style", "value": style}],
        store_description=design.description[:1000])
    audit.log(actor, "create", "catalog_product", product.pk, None,
              {"sku": product.sku, "name": product.name, "made_for_design": design.pk, "frame": row.frame_id})
    row.stock_product = product
    row.save(update_fields=["stock_product", "updated_at"])
    audit.log(actor, "update", "honeycomb_design_price", row.pk, {"stock_product": None},
              {"stock_product": product.pk})
    return product


def design_stock_offer(product, *, lock=False):
    """A design's stock product as the cart sells it: {price, name, image_key, design} while the product is active
    and the design is on sale at its frame (the design's own price, so in stock or not the customer pays the same),
    else None (#361). Only its own row is checked. `lock` (checkout): only the row is locked, after its product
    (checkout locks products in id order and each has one row), never the design: its editors lock the design
    first, so locking it here could deadlock two checkouts of two frames of one design."""
    from .models import HoneycombDesignPrice

    if not product.active or product.deleted_at is not None:
        return None
    row = HoneycombDesignPrice.objects.filter(stock_product=product).only("pk", "design_id").first()
    if row is None:
        return None
    if lock:
        row = HoneycombDesignPrice.objects.select_for_update().filter(pk=row.pk, stock_product=product).first()
        if row is None:  # unlinked meanwhile
            return None
    design = row.design
    row = HoneycombDesignPrice.objects.select_related("frame", "quote").get(pk=row.pk)
    if not (design.published and design.active and design.status == design.Status.READY and design.art_key):
        return None
    status, price, _ = _price_state(row)
    if status != "priced" or not _offered(design, row.frame):
        return None
    return {"price": row.price_override if row.price_override is not None else price, "name": product.name,
            "image_key": design.art_key, "link": f"/designs/honeycomb/{design.pk}"}


def design_queryset():
    """Staff list: by store position (1, 2, ..., then 0 = none), then name."""
    from .models import HoneycombDesign

    return HoneycombDesign.objects.order_by(*_store_order())


def _store_order() -> list:
    from django.db.models import Case, IntegerField, Value, When

    return [Case(When(sort=0, then=Value(1)), default=Value(0), output_field=IntegerField()), "sort", "name", "id"]


def _on_sale():
    from .models import HoneycombDesign

    return HoneycombDesign.objects.filter(published=True, active=True, status=HoneycombDesign.Status.READY) \
        .exclude(art_key="")


def store_designs(featured_only=False, style: str | None = None) -> list[dict]:
    """The honeycomb designs on sale, each with the frames it is priced at (the Owner's price, else the sliced
    one); `style`: one product's only (#329). No costs, no keys."""
    from apps.core import storage
    from apps.inventory.services import available_by_product
    from apps.store.services import design_print_days

    if style is not None and style not in DESIGN_STYLES:
        raise _invalid({"style": [f"One of: {', '.join(DESIGN_STYLES)}."]})
    designs = _on_sale().filter(**({"featured": True} if featured_only else {})).order_by(*_store_order())
    out, sellable = [], {}
    for design in designs:
        if style is not None and engine.clean_settings(design.settings or {})["style"] != style:
            continue
        sellable[design.pk] = _sellable(design)
    offers = stand_offers(FrameSize.objects.filter(
        pk__in={row.frame_id for rows in sellable.values() for row, _ in rows}))
    # printed ahead (#361): read live, like the stands; a frame with none in stock is printed to order
    stocked = {row.pk: row.stock_product for rows in sellable.values() for row, _ in rows
               if row.stock_product_id and row.stock_product.active and row.stock_product.deleted_at is None}
    on_hand = available_by_product({p.pk for p in stocked.values()})
    print_days = design_print_days()

    def stock(row):
        product = stocked.get(row.pk)
        left = on_hand.get(product.pk, 0) if product else 0
        return {"sku": product.sku, "available": left} if left > 0 else None
    for design in designs:
        if design.pk not in sellable:
            continue
        frames = sellable[design.pk]
        if not frames:
            continue
        out.append({"id": design.pk, "kind": "honeycomb", "name": design.name, "description": design.description,
                    "style": (design.settings or {}).get("style", "honeycomb"),
                    "image_url": storage.download_url(design.art_key, DESIGN_LINK_SECONDS), "orient": design.orient,
                    "frames": [{"frame": {"id": row.frame_id, "name": row.frame.name, "shape": row.frame.shape,
                                          "addon_name": row.frame.addon_name}, "price": _money(price),
                                # the desk stand that fits it in the design's orientation, while in stock (#340)
                                "stand": offers.get((row.frame_id, design.orient)),
                                "stock": stock(row)}
                               for row, price in frames],
                    "print_days": print_days,
                    **({"sort": design.sort} if featured_only else {})})  # the home page merges both kinds
    return out


def create_design_quote(*, design_id, frame_id):
    """A customer quote for a design at one frame, priced and accepted at once: copies of the design's prepared
    image, parts, sliced files and print preview under the quote's own folder, so checkout, units and retention
    work as for a photo. 404 unless the design is on sale at that frame. The caller has checked Turnstile."""
    import datetime
    import io
    import uuid
    import zipfile

    from django.utils import timezone

    from apps.core import storage

    from .models import HoneycombQuote

    design = _on_sale().filter(pk=design_id).first()
    found = [(row, price) for row, price in (_sellable(design) if design else []) if row.frame_id == frame_id]
    if not found:
        raise NotFound("This design is not on sale in that frame.")
    row, price = found[0]
    source = row.quote
    try:
        zip_bytes = storage.read_bytes(source.stl_zip_key)
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
            preview = archive.read("preview.png") if "preview.png" in archive.namelist() else None
        files = {"art": storage.read_bytes(design.art_key), "prepared": storage.read_bytes(source.prepared_key),
                 "sliced": {name: storage.read_bytes(key) for name, key in (source.sliced_keys or {}).items()}}
    except Exception as exc:  # noqa: BLE001 - re-priced or new art at this moment: its files just went
        import logging

        logging.getLogger(__name__).warning("Design quote for design %s at frame %s: %s", design_id, frame_id, exc)
        raise DomainError("design_unavailable", "This design is being updated; please try again in a few minutes.",
                          {"design": design_id}) from exc
    token = uuid.uuid4()
    folder = f"store/honeycomb/{token}/checked"
    written = []

    def put(name, data, content_type):
        written.append(storage.put_bytes(f"{folder}/{name}", data, content_type))
        return written[-1]

    try:
        ext = design.art_key.rsplit(".", 1)[-1].lower()
        # the artwork stands in for the photo: the unit keeps a copy, as for a customer's own
        photo_key = put(f"photo.{ext}", files["art"], _content_type(ext))
        prepared_key = put("prepared.png", files["prepared"], "image/png")
        zip_key = put("parts.zip", zip_bytes, "application/zip")
        sliced = {name: put(f"sliced/{name[:-4]}.gcode.3mf", data, "model/3mf")
                  for name, data in files["sliced"].items()}
        # the canvas the customer "saw": the print preview; checkout seals it like a customer's own
        preview_key = ""
        if preview:
            written.append(storage.put_bytes(f"store/honeycomb/{token}/preview.png", preview, "image/png"))
            preview_key = written[-1]
        now = timezone.now()
        with transaction.atomic():
            return HoneycombQuote.objects.create(
                token=token, status=HoneycombQuote.Status.PRICED, sold_design=design, photo_key=photo_key,
                prepared_key=prepared_key,
                client_preview_key=preview_key, stl_zip_key=zip_key, sliced_keys=sliced, frame=row.frame,
                frame_spec=source.frame_spec, settings=source.settings,
                est_grams=source.final_grams, est_minutes=source.final_minutes, est_price=price,
                final_grams=source.final_grams, final_minutes=source.final_minutes, final_price=price,
                price_steps=dict(source.price_steps or {}),
                price_accepted_at=now, slice_profiles=dict(source.slice_profiles or {}),
                expires_at=now + datetime.timedelta(hours=_keep_hours()))
    except Exception:
        _delete_quiet(*written)
        raise


def check_design_still_on_sale(quote) -> None:
    """Checkout: a customer's design quote is ordered only while the design is still on sale in that frame (at any
    price: the quote's price holds). 409 design_unavailable otherwise, as for lithophane designs."""
    if quote.sold_design_id is None:
        return
    design = _on_sale().filter(pk=quote.sold_design_id).first()
    if design is None or not any(row.frame_id == quote.frame_id for row, _ in _sellable(design)):
        raise DomainError("design_unavailable", "This design is no longer on sale.", {"design": quote.sold_design_id})
