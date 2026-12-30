"""Public store rules (docs/06 "Public store API"). Pricing, orders and lithophane units use the other
apps' services; this app holds only what is particular to anonymous customers."""
from __future__ import annotations

import json
import logging
from pathlib import Path
import urllib.parse
import urllib.request

from decimal import Decimal

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models import Count, Max

from apps.core.exceptions import DomainError
from apps.core.services import photo_product_on_sale, require_photo_product

SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
FAKE_TOKEN = "test-pass"  # accepted only when TURNSTILE_ALLOW_FAKE (on by default with DEBUG)
log = logging.getLogger(__name__)


def verify_turnstile(token, ip: str | None) -> None:
    """Check a Cloudflare Turnstile token, or raise 400 captcha_failed. Any doubt is a refusal:
    a missing secret, a network error or an unreadable answer refuse the request."""
    token = token if isinstance(token, str) else ""
    if not token or len(token) > 2048:
        raise _failed()
    if token == FAKE_TOKEN:
        if settings.TURNSTILE_ALLOW_FAKE and not settings.TURNSTILE_SECRET:
            return
        # the store sends it when it was built without VITE_TURNSTILE_SITEKEY: refuse, never ask Cloudflare,
        # and say why, or every quote and order fails with nothing in the log
        log.error("Turnstile: refused the development token; the store was built without VITE_TURNSTILE_SITEKEY "
                  "(or this API needs TURNSTILE_ALLOW_FAKE and no TURNSTILE_SECRET for local use)")
        raise _failed()
    if not settings.TURNSTILE_SECRET:
        log.error("Turnstile is not configured (TURNSTILE_SECRET); store requests are refused")
        raise _failed()
    data = urllib.parse.urlencode({"secret": settings.TURNSTILE_SECRET, "response": token,
                                   **({"remoteip": ip} if ip else {})}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(SITEVERIFY_URL, data=data, method="POST"),
                                    timeout=settings.TURNSTILE_TIMEOUT_SECONDS) as response:
            answer = json.loads(response.read(64 * 1024).decode("utf-8"))
    except Exception:  # noqa: BLE001 - network, TLS, JSON: refuse, never let a bot through on an error
        log.warning("Turnstile check could not be completed", exc_info=True)
        raise _failed() from None
    if not (isinstance(answer, dict) and answer.get("success") is True):
        raise _failed()
    hosts = _store_hosts()
    if hosts and answer.get("hostname") not in hosts:  # a token solved on some other site
        raise _failed()


def _store_hosts() -> set[str]:
    return {urllib.parse.urlsplit(origin).hostname for origin in settings.CORS_ALLOWED_ORIGINS} - {None}


def _failed() -> DomainError:
    return DomainError("captcha_failed", "The anti-bot check failed; reload the page and try again",
                       status_code=400)


# ---- lithophane options (docs/06 "GET /store/lithophane/options/") ----------------------------------------

OPTIONS_CACHE_SECONDS = 600
WHITE = 255  # an all-white photo: thinnest everywhere and no detail, so no real photo can cost less


def lithophane_options() -> dict:
    """The active sizes in store order with a "from" price each, the turnaround and the currency.
    Cached; the key holds a fingerprint of sizes, settings and tariffs, so any change shows at once."""
    key = f"store:lithophane-options:{_fingerprint()}"
    answer = cache.get(key)
    if answer is None:
        answer = _build_options()
        cache.set(key, answer, OPTIONS_CACHE_SECONDS)
    return {**answer, "on_sale": photo_product_on_sale("lithophane")}


def _fingerprint() -> str:
    from apps.catalog.models import BomLine, Component, LithophaneSize, Printer
    from apps.core.models import ElectricityTariff, Setting
    from apps.sales.models import Channel

    parts = []
    # bills of materials and their components are in every price (#320)
    for model in (LithophaneSize, Setting, ElectricityTariff, Printer, Channel, BomLine, Component):
        agg = model.objects.aggregate(n=Count("pk"), at=Max("updated_at"))
        parts.append(f"{agg['n']}@{agg['at'].timestamp() if agg['at'] else 0}")
    # a tariff that came into force, or a new time-of-day slot, changes prices without any row changing:
    # the tariff in force and the half hour (slots start on the hour or half hour) are part of the key
    from django.utils import timezone

    from apps.core.tariff import tariff_at

    now = timezone.localtime()
    in_force = tariff_at(now)
    parts.append(f"t{in_force.pk if in_force else 0}-{now:%Y%m%d%H}{now.minute // 30}")
    return "-".join(parts)


def _build_options() -> dict:
    from apps.catalog.models import LithophaneSize
    sizes = []
    for size in LithophaneSize.objects.filter(active=True).order_by("sort_order", "id"):
        sizes.append({
            "id": size.pk, "name": size.name, "width_mm": size.width_mm, "height_mm": size.height_mm,
            "orientation": size.orientation, "min_thickness_mm": size.min_thickness_mm,
            "max_thickness_mm": size.max_thickness_mm, "border_mm": size.border_mm,
            "addon_name": size.addon_name, "from_price": _from_price(size),
        })
    return {"sizes": sizes, "turnaround_days": _turnaround_days(), "currency": "INR"}


def _turnaround_days(key: str = "lithophane_turnaround_days") -> int:
    """A days setting, or its default (with a warning) when a stored value breaks its rule: the public
    list never fails over it."""
    from apps.core.services import DEFAULTS, get_setting, parse_setting

    raw = get_setting(key)
    try:
        return int(parse_setting(key, raw))
    except (ValueError, TypeError):
        log.warning("Setting %s %r is not valid; showing the default", key, raw)
        return int(DEFAULTS[key])


def design_print_days() -> int:
    """A ready-made design out of stock is printed to order and ships within this many days (#361)."""
    return _turnaround_days("design_print_days")


def geometry_params(size):
    from apps.production.lithophane_geometry import LithophaneParams

    return LithophaneParams(width_mm=float(size.width_mm), height_mm=float(size.height_mm),
                            min_mm=float(size.min_thickness_mm), max_mm=float(size.max_thickness_mm),
                            border_mm=float(size.border_mm))


def floor_stats(size) -> dict:
    """Geometry stats of the size's all-white panel (thinnest everywhere, no detail): the least plastic and
    time any photo can need. Cached per version of the size."""
    import io

    from PIL import Image

    from apps.production import lithophane_geometry as geo

    key = f"store:floor:{size.pk}:{size.updated_at.timestamp() if size.updated_at else 0}"
    stats = cache.get(key)
    if stats is None:
        params = geometry_params(size)
        buf = io.BytesIO()
        Image.new("L", (64, 64), WHITE).save(buf, "PNG")
        stats = geo.stats(geo.heightmap(buf.getvalue(), params), params)
        cache.set(key, stats, 24 * 3600)
    return stats


def price_for(size, *, volume_mm3, detail_mm) -> Decimal:
    """The quote for a panel of this size with these geometry stats, add-on included."""
    from apps.production.services import estimate_lithophane
    from apps.sales.services import quote_price

    estimate = estimate_lithophane(volume_mm3=volume_mm3, height_mm=size.height_mm, detail_mm=detail_mm)
    return quote_price(grams=estimate["grams"], minutes=estimate["minutes"],
                       parts=size)["suggested_price"]


def _from_price(size) -> Decimal | None:
    """The lowest quote for this size: its all-white panel, add-on included. None while the store cannot
    quote (no pricing printer or store channel, or a bad setting) or anything else goes wrong for this one
    size: the list still shows."""
    try:
        stats = floor_stats(size)
        return price_for(size, volume_mm3=stats["volume_mm3"], detail_mm=stats["detail_mm"])
    except Exception:  # noqa: BLE001 - one size without a price must not take the whole list down
        log.warning("No store price for size %s", size.pk, exc_info=True)
        return None


# ---- instant estimate (docs/06 "POST /store/lithophane/estimate/") ----------------------------------------

ESTIMATE_SLACK = Decimal("0.01")  # the browser resamples the photo its own way (docs/05 parity: within 1 %)


def offered_size(size_id):
    from rest_framework.exceptions import NotFound

    from apps.catalog.models import LithophaneSize

    size = LithophaneSize.objects.filter(pk=size_id, active=True).first()
    if size is None:
        raise NotFound("This size is not offered.")
    return size


def estimate_price(*, size_id, volume_mm3: Decimal, detail_mm: Decimal) -> dict:
    """The instant price of a photo on this size from the browser's geometry stats."""
    require_photo_product("lithophane")
    size = offered_size(size_id)
    return {"price": checked_estimate(size, volume_mm3=volume_mm3, detail_mm=detail_mm)["price"],
            "eta_days": _turnaround_days(), "currency": "INR"}


def checked_estimate(size, *, volume_mm3: Decimal, detail_mm: Decimal) -> dict:
    """Grams, minutes and price from the browser's geometry stats. The stats must be possible for the
    size (400 bad_estimate), and the price is never below the size's floor."""
    from apps.production.lithophane_geometry import DEFAULT_MM_PER_PX, grid_size
    from apps.production.services import estimate_lithophane

    floor = floor_stats(size)
    low = Decimal(str(floor["volume_mm3"])) * (1 - ESTIMATE_SLACK)
    high = size.width_mm * size.height_mm * size.max_thickness_mm * (1 + ESTIMATE_SLACK)
    nx, ny = grid_size(geometry_params(size), DEFAULT_MM_PER_PX)
    most_detail = Decimal((ny + 1) * nx) * (size.max_thickness_mm - size.min_thickness_mm)
    errors = {}
    if not low <= volume_mm3 <= high:
        errors["volume_mm3"] = [f"Not possible for {size.name}."]
    if not 0 <= detail_mm <= most_detail:
        errors["detail_mm"] = [f"Not possible for {size.name}."]
    if errors:
        raise DomainError("bad_estimate", "These figures do not fit this size; reload the page and try again",
                          errors, status_code=400)
    # volume and detail are checked one by one, so a pair no real panel has (the floor's volume with no
    # detail at all) could still price lower; and the time coefficients are settings that may be negative.
    # The size's floor price is therefore a hard minimum.
    given = price_for(size, volume_mm3=volume_mm3, detail_mm=detail_mm)
    floor_price = price_for(size, volume_mm3=floor["volume_mm3"], detail_mm=floor["detail_mm"])
    # the stored grams and minutes are never below the floor's either, like the price
    estimate = estimate_lithophane(volume_mm3=volume_mm3, height_mm=size.height_mm, detail_mm=detail_mm)
    least = estimate_lithophane(volume_mm3=floor["volume_mm3"], height_mm=size.height_mm,
                                detail_mm=floor["detail_mm"])
    return {"grams": max(estimate["grams"], least["grams"]), "minutes": max(estimate["minutes"], least["minutes"]),
            "price": max(given, floor_price)}


# ---- quotes (docs/06 "POST /store/lithophane/quotes/") --------------------------------------------------

QUOTE_DAYS = 7  # a quote holds, and an unpaid one is deleted with its files, after this (docs/05)
UPLOAD_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}  # what a browser canvas makes
MAX_PHOTO_BYTES = 10 * 1024 * 1024
MAX_PREVIEW_BYTES = 3 * 1024 * 1024


def _quote_key(quote, kind, content_type) -> str:
    return f"store/quotes/{quote.token}/{kind}.{UPLOAD_TYPES[content_type]}"


def create_quote(*, size_id, params: dict, volume_mm3: Decimal, detail_mm: Decimal, photo_content_type: str,
                 preview_content_type: str) -> tuple:
    """A new quote with its instant estimate, and links to PUT the cropped photo and the preview to.
    The caller has checked Turnstile and consent. Returns (quote, photo link, preview link)."""
    import datetime

    from django.db import transaction
    from django.utils import timezone

    from apps.core import storage

    from .models import LithophaneQuote

    require_photo_product("lithophane")
    size = offered_size(size_id)
    estimate = checked_estimate(size, volume_mm3=volume_mm3, detail_mm=detail_mm)
    now = timezone.now()
    with transaction.atomic():
        quote = LithophaneQuote.objects.create(
            size=size, params=params, est_volume_mm3=volume_mm3, est_detail_mm=detail_mm,
            est_grams=estimate["grams"], est_minutes=estimate["minutes"], est_price=estimate["price"],
            consent_at=now, expires_at=now + datetime.timedelta(days=QUOTE_DAYS))
        quote.photo_key = _quote_key(quote, "photo", photo_content_type)
        quote.preview_key = _quote_key(quote, "preview", preview_content_type)
        quote.save(update_fields=["photo_key", "preview_key", "updated_at"])
    return (quote, storage.upload_url(quote.photo_key, photo_content_type),
            storage.upload_url(quote.preview_key, preview_content_type))


def submit_quote(token):
    """The photo is uploaded: check it and start the exact slice. 409 wrong_status unless the quote waits
    for its upload and has not expired; 409 not_on_sale (#385); 409 photo_missing;
    400 file_too_large / file_empty."""
    from django.db import transaction
    from django.utils import timezone
    from rest_framework.exceptions import NotFound

    from apps.core import storage

    from . import tasks
    from .models import LithophaneQuote

    with transaction.atomic():
        quote = LithophaneQuote.objects.select_for_update().filter(token=token).filter(is_test=False).first()
        if quote is None:
            raise NotFound("Quote not found.")
        if quote.status != LithophaneQuote.Status.AWAITING_UPLOAD or quote.expires_at <= timezone.now():
            state = "expired" if quote.status == LithophaneQuote.Status.AWAITING_UPLOAD else quote.status
            raise DomainError("wrong_status", f"This quote is {state}; start a new one if needed",
                              {"status": state})
        require_photo_product("lithophane")  # the exact price comes from here, as from honeycomb request_price
        if not storage.exists(quote.photo_key):
            raise DomainError("photo_missing", "The photo has not arrived; upload it again (ask for new links)", {})
        # The upload links still work for a while: what is checked is exactly what is copied to keys the
        # customer cannot write to (no size from an earlier HEAD), so a later upload can never swap the photo
        # the slicer reads, nor slip a huge file past the limit.
        photo = _checked_bytes(quote.photo_key, MAX_PHOTO_BYTES, "photo")
        has_preview = storage.exists(quote.preview_key)
        preview = _checked_bytes(quote.preview_key, MAX_PREVIEW_BYTES, "preview") if has_preview else None
        quote.photo_key = _seal(quote.photo_key, photo)
        quote.preview_key = _seal(quote.preview_key, preview) if has_preview else ""
        quote.status = LithophaneQuote.Status.SLICING
        quote.save(update_fields=["photo_key", "preview_key", "status", "updated_at"])
        transaction.on_commit(lambda: tasks.slice_quote.delay(quote.pk))
    return quote


def _checked_bytes(key, limit, field) -> bytes:
    """The uploaded file, read once and capped at `limit` + 1 bytes: 400 file_empty / file_too_large."""
    from apps.core import storage

    data = storage.read_head(key, limit + 1)
    if not data:
        raise DomainError("file_empty", f"The {field} is empty; upload it again", {field: ["Empty file."]},
                          status_code=400)
    if len(data) > limit:
        raise DomainError("file_too_large", f"The {field} is larger than {limit // (1024 * 1024)} MB",
                          {field: [f"At most {limit // (1024 * 1024)} MB."]}, status_code=400)
    return data


def _seal(key, data) -> str:
    """Store the checked bytes under `checked/` (no upload link ever points there) and delete the original."""
    from apps.core import storage

    folder, name = key.rsplit("/", 1)
    sealed = f"{folder}/checked/{name}"
    storage.put_bytes(sealed, data, _content_type(name))
    storage.delete(key)
    return sealed


def _content_type(name) -> str:
    ext = name.rsplit(".", 1)[-1]
    return next((t for t, e in UPLOAD_TYPES.items() if e == ext), "application/octet-stream")


def new_upload_links(token) -> dict:
    """Fresh upload links for a quote that still waits for its photo (the first ones last only minutes)."""
    from django.utils import timezone
    from rest_framework.exceptions import NotFound

    from apps.core import storage

    from .models import LithophaneQuote

    quote = LithophaneQuote.objects.filter(token=token).filter(is_test=False).first()
    if quote is None:
        raise NotFound("Quote not found.")
    if quote.status != LithophaneQuote.Status.AWAITING_UPLOAD or quote.expires_at <= timezone.now():
        state = "expired" if quote.status == LithophaneQuote.Status.AWAITING_UPLOAD else quote.status
        raise DomainError("wrong_status", f"This quote is {state}; start a new one if needed", {"status": state})
    return {"token": quote.token,
            "photo_upload_url": storage.upload_url(quote.photo_key, _content_type(quote.photo_key)),
            "preview_upload_url": storage.upload_url(quote.preview_key, _content_type(quote.preview_key))}


# ---- the exact slice (docs/04 "Web lithophane order") ------------------------------------------------------

THREE_MF = "application/vnd.ms-package.3dmanufacturing-3dmodel+xml"
MODEL_FILE, SLICED_FILE = "model.stl", "sliced.gcode.3mf"  # under store/quotes/<token>/checked/
AUTO_ACCEPT = Decimal("0.10")  # a final price at most 10 % above the estimate needs no second yes
SLICE_ATTEMPTS = 2  # one retry covers a passing storage or worker hiccup; a model that cannot slice fails twice


def run_quote_slice(quote_id) -> str:
    """Build the quote's model from its sealed photo, slice it and fix the final price. Returns what happened:
    "skipped" (not slicing: already done or gone), "ready" or "failed". Safe to run twice."""
    from django.db import transaction

    from .models import LithophaneQuote

    from django.utils import timezone

    with transaction.atomic():
        quote = LithophaneQuote.objects.select_for_update().select_related("size").filter(pk=quote_id).first()
        if quote is None or quote.status != LithophaneQuote.Status.SLICING:
            return "skipped"
        quote.slice_started_at = timezone.now()  # time waiting in the queue does not count as stuck
        quote.save(update_fields=["slice_started_at", "updated_at"])
    from apps.production.lithophane_geometry import GeometryError
    from apps.production.slicer import SliceFailed

    result, reason = None, ""
    for attempt in range(1, SLICE_ATTEMPTS + 1):
        try:
            result = _slice_and_price(quote)
            break
        except Exception as exc:  # noqa: BLE001 - any failure is recorded on the quote, never lost
            reason = getattr(exc, "reason", "") or f"{type(exc).__name__}: {exc}"
            log.warning("Quote %s slice attempt %s failed: %s", quote.token, attempt, reason)
            # a bad photo, a model the slicer refuses or times out on, or a missing setting fails the same
            # way again: retry only what may pass (storage or worker hiccups), and keep the one worker free
            if isinstance(exc, (DomainError, GeometryError, SliceFailed, ValueError)):
                break
    if result is None:
        return _fail(quote_id, reason)
    outcome = _finish(quote_id, result)
    if outcome != "ready":  # the quote moved on meanwhile: keep no files made from the customer's photo
        _delete_quiet(result["stl_key"], result["sliced_3mf_key"])
    return outcome


def _slice_and_price(quote) -> dict:
    from apps.core import storage
    from apps.production import lithophane_geometry as geo
    from apps.production.profiles import lithophane_profiles, version_ids
    from apps.production.slicer import slice_stl
    from apps.sales.services import quote_price, steps_snapshot

    if storage.size(quote.photo_key) > MAX_PHOTO_BYTES:  # second line of defence after submit
        raise ValueError("The photo is larger than allowed.")
    # can the store price at all? (fails fast, before minutes of slicing)
    quote_price(grams=quote.est_grams or 1, minutes=quote.est_minutes or 1, parts=quote.size)
    base = geometry_params(quote.size)
    params = geo.LithophaneParams(
        width_mm=base.width_mm, height_mm=base.height_mm, min_mm=base.min_mm, max_mm=base.max_mm,
        border_mm=base.border_mm, brightness=float(quote.params.get("brightness", 0)),
        contrast=float(quote.params.get("contrast", 1)))
    hm = geo.heightmap(storage.read_bytes(quote.photo_key), params, geo.DEFAULT_MM_PER_PX)
    stl = geo.to_stl(hm, params, standing=True)
    profiles = lithophane_profiles(quote.size)
    sliced = slice_stl(stl, profiles=profiles)
    steps = quote_price(grams=sliced.grams, minutes=sliced.minutes, parts=quote.size)
    price = steps["suggested_price"]
    # the files are written last, so a failure before this leaves nothing made from the photo behind
    folder = f"store/quotes/{quote.token}/checked"
    stl_key = storage.put_bytes(f"{folder}/{MODEL_FILE}", stl, "model/stl")
    sliced_key = storage.put_bytes(f"{folder}/{SLICED_FILE}", sliced.gcode_3mf, THREE_MF)
    built_with = {"min_mm": str(quote.size.min_thickness_mm), "max_mm": str(quote.size.max_thickness_mm),
                  "border_mm": str(quote.size.border_mm)}
    return {"stl_key": stl_key, "sliced_3mf_key": sliced_key, "final_grams": Decimal(str(sliced.grams)),
            "final_minutes": sliced.minutes, "final_price": price, "price_steps": steps_snapshot(steps),
            "slice_profiles": version_ids(profiles),
            "params": {**(quote.params or {}), "thickness": built_with}}


def _finish(quote_id, result: dict) -> str:
    import datetime

    from django.db import transaction
    from django.utils import timezone

    from .models import LithophaneQuote

    with transaction.atomic():
        quote = LithophaneQuote.objects.select_for_update().get(pk=quote_id)
        if quote.status != LithophaneQuote.Status.SLICING:  # someone else finished or expired it meanwhile
            return "skipped"
        for field, value in result.items():
            setattr(quote, field, value)
        now = timezone.now()
        quote.status = LithophaneQuote.Status.READY
        quote.expires_at = now + datetime.timedelta(days=QUOTE_DAYS)
        # cheaper than the estimate, or at most 10 % dearer: no second yes is needed from the customer
        if quote.est_price and quote.final_price <= quote.est_price * (1 + AUTO_ACCEPT):
            quote.price_accepted_at = now
        quote.save()
    return "ready"


def _delete_quiet(*keys) -> None:
    from apps.core import storage

    for key in keys:
        try:
            storage.delete(key)
        except Exception:  # noqa: BLE001 - the purge job takes whatever is left
            log.warning("Could not delete %s", key, exc_info=True)


def _fail(quote_id, reason: str) -> str:
    from django.db import transaction

    from .models import LithophaneQuote

    reason = (reason or "Unknown error.")[:500]
    with transaction.atomic():
        quote = LithophaneQuote.objects.select_for_update().get(pk=quote_id)
        if quote.status != LithophaneQuote.Status.SLICING:
            return "skipped"
        quote.status, quote.failure_reason = LithophaneQuote.Status.FAILED, reason
        quote.save(update_fields=["status", "failure_reason", "updated_at"])
    logging.getLogger("apps.core.alerts").error("Owner alert: store quote %s could not be sliced: %s",
                                                quote.token, reason)
    return "failed"


# ---- polling and accepting (docs/06 "GET /store/lithophane/quotes/{token}/") -------------------------------

STUCK_MINUTES = 30  # a slice that has not finished by now never will: the worker died or never got the task
FAILED_MESSAGE = "We could not prepare this photo. Please try another photo, or contact us."


def _quotes(include_tests: bool):
    """Customer paths never see a staff test quote (`is_test`): its token answers 404 there."""
    from .models import LithophaneQuote

    qs = LithophaneQuote.objects.select_related("size")
    return qs if include_tests else qs.filter(is_test=False)


def _locked_quote(token, include_tests=False):
    from rest_framework.exceptions import NotFound

    quote = _quotes(include_tests).select_for_update().filter(token=token).first()
    if quote is None:
        raise NotFound("Quote not found.")
    return quote


QUEUE_HOURS = 6  # a quote queued this long without the worker starting it: the queue is not being served


def _state_change(quote) -> tuple | None:
    """What a read should change, or None: past its expiry a quote never ordered is `expired` (checked first:
    an expired quote needs no alert); a slice the worker began over STUCK_MINUTES ago, or one never started
    after QUEUE_HOURS, is `failed`, and the Owner is told. Time in the queue alone is not "stuck"."""
    import datetime

    from django.utils import timezone

    from .models import LithophaneQuote

    S = LithophaneQuote.Status
    now = timezone.now()
    if quote.status in (S.AWAITING_UPLOAD, S.SLICING, S.READY, S.FAILED) and quote.expires_at <= now:
        return S.EXPIRED, ""
    if quote.status == S.SLICING:
        if quote.slice_started_at and quote.slice_started_at <= now - datetime.timedelta(minutes=STUCK_MINUTES):
            return S.FAILED, "The slice did not finish."
        if not quote.slice_started_at and quote.updated_at <= now - datetime.timedelta(hours=QUEUE_HOURS):
            return S.FAILED, "The slicer never started this quote."
    return None


def _refresh_state(token, include_tests=False):
    """Read the quote; when its state must change, change it under a lock in its own committed transaction
    (so a later refusal cannot roll it back), with the Owner alert sent once it is saved."""
    from django.db import transaction
    from rest_framework.exceptions import NotFound

    quote = _quotes(include_tests).filter(token=token).first()
    if quote is None:
        raise NotFound("Quote not found.")
    if _state_change(quote) is None:
        return quote
    with transaction.atomic():
        quote = _locked_quote(token, include_tests)
        change = _state_change(quote)  # again, under the lock
        if change:
            quote.status, reason = change
            fields = ["status", "updated_at"]
            if reason:
                quote.failure_reason = reason
                fields.append("failure_reason")
                token_, why = quote.token, reason
                transaction.on_commit(lambda: logging.getLogger("apps.core.alerts").error(
                    "Owner alert: store quote %s failed: %s Is the slicer worker running?", token_, why))
            quote.save(update_fields=fields)
    return quote


def quote_view(quote) -> dict:
    """What a customer may see of a quote: no storage keys, costs or failure reasons."""
    from apps.core import storage

    from .models import LithophaneQuote

    S = LithophaneQuote.Status
    live = quote.status not in (S.EXPIRED, S.FAILED)
    return {
        "token": quote.token, "status": quote.status,
        "size": {"id": quote.size_id, "name": quote.size.name},
        "design": {"id": quote.design_id, "name": quote.design.name} if quote.design_id else None,
        "est_price": quote.est_price, "final_price": quote.final_price if quote.status in (S.READY, S.ORDERED) else None,
        "needs_acceptance": quote.status == S.READY and quote.price_accepted_at is None,
        "expires_at": quote.expires_at,
        # before submit the preview may not be there yet; after it, it is sealed under checked/
        "preview_url": (storage.download_url(quote.preview_key, 300)
                        if live and quote.preview_key and quote.status != S.AWAITING_UPLOAD else None),
        "message": FAILED_MESSAGE if quote.status == S.FAILED else "",
    }


def read_quote(token) -> dict:
    return quote_view(_refresh_state(token))


def accept_quote(token) -> dict:
    """The customer accepts the final price (needed when it is more than 10 % above the estimate)."""
    from django.db import transaction
    from django.utils import timezone

    from .models import LithophaneQuote

    _refresh_state(token)  # committed on its own, so the refusal below cannot undo it
    with transaction.atomic():
        quote = _locked_quote(token)
        if quote.status == LithophaneQuote.Status.EXPIRED:
            raise DomainError("quote_expired", "This quote has expired; start a new one", {"status": quote.status})
        if quote.status != LithophaneQuote.Status.READY:
            raise DomainError("wrong_status", f"This quote is {quote.status}; there is no price to accept yet",
                              {"status": quote.status})
        if quote.price_accepted_at is None:
            quote.price_accepted_at = timezone.now()
            quote.save(update_fields=["price_accepted_at", "updated_at"])
    return quote_view(quote)


# ---- nightly purge (docs/05 "lithophane_quote", privacy) ----------------------------------------------------

QUOTE_KEY_FIELDS = ("photo_key", "preview_key", "stl_key", "sliced_3mf_key")


def _all_quote_keys(quote) -> list[str]:
    """Every key a quote may have left: the stored ones, plus whatever an upload link could have written
    (a late upload after submit), in the upload folder and under checked/."""
    keys = [getattr(quote, f) for f in QUOTE_KEY_FIELDS if getattr(quote, f)]
    base = f"store/quotes/{quote.token}"
    for folder in (base, f"{base}/checked"):
        for kind in ("photo", "preview"):
            keys += [f"{folder}/{kind}.{ext}" for ext in UPLOAD_TYPES.values()]
    keys += [f"{base}/checked/{MODEL_FILE}", f"{base}/checked/{SLICED_FILE}"]
    return list(dict.fromkeys(keys))


def delete_quote_files(quote) -> None:
    """Delete every file a quote may have (photo, preview, model, sliced file, late uploads) and blank its keys.
    Used when its lithophane unit's photo reaches the end of its retention. Raises on a storage failure, so
    the caller's transaction keeps the keys and retries."""
    from apps.core import audit, storage

    for key in _all_quote_keys(quote):
        storage.delete(key)
    before = {f: getattr(quote, f) for f in QUOTE_KEY_FIELDS}
    for field in QUOTE_KEY_FIELDS:
        setattr(quote, field, "")
    quote.save(update_fields=[*QUOTE_KEY_FIELDS, "updated_at"])
    audit.log(None, "update", "store_lithophanequote", quote.pk, before, {"files": "deleted", "reason": "retention"})


def purge_store_quotes(now=None) -> dict:
    """Nightly: a quote that was never ordered is deleted with every file made from the customer's photo once
    it has expired (7 days), and set `expired`. Ordered quotes are left alone: their photo belongs to the
    lithophane unit and follows its retention. Each quote has its own transaction; a storage failure keeps
    the quote's keys, is alerted, and is retried the next night. Safe to run again."""
    import datetime

    from django.db import transaction
    from django.db.models import Q
    from django.utils import timezone

    from apps.core import audit, storage

    from .models import LithophaneQuote

    S = LithophaneQuote.Status
    now = now or timezone.now()
    # an upload link handed out just before expiry still works for its lifetime: wait that long, so no
    # file can be written after the purge (it would never be looked at again)
    cutoff = now - datetime.timedelta(seconds=storage.link_lifetime())
    has_files = Q()
    for field in QUOTE_KEY_FIELDS:
        has_files |= ~Q(**{field: ""})
    candidates = (LithophaneQuote.objects.exclude(status=S.ORDERED).filter(expires_at__lte=cutoff)
                  .filter(has_files | ~Q(status=S.EXPIRED)).order_by("id"))
    purged, failed = 0, []
    for quote in candidates:
        try:
            with transaction.atomic():
                locked = LithophaneQuote.objects.select_for_update().get(pk=quote.pk)
                if locked.status == S.ORDERED or locked.expires_at > cutoff:
                    continue  # ordered or extended meanwhile
                for key in _all_quote_keys(locked):
                    storage.delete(key)
                before = {"status": locked.status, **{f: getattr(locked, f) for f in QUOTE_KEY_FIELDS}}
                for field in QUOTE_KEY_FIELDS:
                    setattr(locked, field, "")
                locked.status = S.EXPIRED
                locked.save(update_fields=[*QUOTE_KEY_FIELDS, "status", "updated_at"])
                audit.log(None, "update", "store_lithophanequote", locked.pk, before,
                          {"status": S.EXPIRED, "files": "deleted", "reason": "retention"})
            purged += 1
        except Exception as exc:  # noqa: BLE001 - one bad file must not keep the other quotes
            failed.append(f"{quote.token}: {exc}")
    if failed:
        logging.getLogger("apps.core.alerts").error(
            "Owner alert: %d expired store quote(s) could not be deleted: %s", len(failed), "; ".join(failed))
    return {"purged": purged, "failed": len(failed)}


# ---- staff test slice of a size (docs/06 "POST /lithophane-sizes/{id}/test-slice/") ---------------------------

SAMPLE_PHOTO = Path(__file__).resolve().parent / "fixtures" / "sample.jpg"  # NASA portrait, public domain


def start_test_slice(size):
    """A staff-only quote for this size from the bundled sample photo, run through the customer pipeline, so
    the price can be checked before the size goes on sale. No customer data is involved."""
    import datetime

    from django.db import transaction
    from django.utils import timezone

    from apps.core import storage
    from apps.production import lithophane_geometry as geo

    from . import tasks
    from .models import LithophaneQuote

    photo = SAMPLE_PHOTO.read_bytes()
    params = geometry_params(size)
    stats = geo.stats(geo.heightmap(photo, params), params)
    estimate = checked_estimate(size, volume_mm3=Decimal(str(stats["volume_mm3"])),
                                detail_mm=Decimal(str(stats["detail_mm"])))
    now = timezone.now()
    with transaction.atomic():
        quote = LithophaneQuote.objects.create(
            size=size, is_test=True, est_volume_mm3=Decimal(str(stats["volume_mm3"])),
            est_detail_mm=Decimal(str(stats["detail_mm"])), est_grams=estimate["grams"],
            est_minutes=estimate["minutes"], est_price=estimate["price"], consent_at=now,
            status=LithophaneQuote.Status.SLICING, expires_at=now + datetime.timedelta(days=QUOTE_DAYS))
        quote.photo_key = storage.put_bytes(f"store/quotes/{quote.token}/checked/photo.jpg", photo, "image/jpeg")
        quote.save(update_fields=["photo_key", "updated_at"])
        transaction.on_commit(lambda: tasks.slice_quote.delay(quote.pk))
    return quote


def _profile_versions(recorded: dict, found: dict) -> list[dict]:
    """A quote's recorded profile versions as [{kind, profile, name, number}] for staff; `found` holds the
    versions by id (one query for every quote shown)."""
    ids = {kind: pk for kind, pk in (recorded or {}).items() if isinstance(pk, int) and not isinstance(pk, bool)}
    return [{"kind": kind, "profile": found[pk].profile_id, "name": found[pk].profile.name,
             "number": found[pk].number} for kind, pk in ids.items() if pk in found]


def last_test(size, *, with_costs: bool) -> dict | None:
    """The size's latest test slice, for staff: its state and figures, a 5-minute link to the sliced file,
    and with `core.view_costs` the price steps."""
    from apps.core import storage
    from apps.sales.services import quote_price

    from .models import LithophaneQuote

    tests = list(LithophaneQuote.objects.filter(size=size, is_test=True).order_by("-id")[:2])
    if not tests:
        return None
    from apps.production.models import SlicerProfileVersion

    # a test that never ran ends failed, not slicing: the one before it too
    tests = [_refresh_state(t.token, include_tests=True) for t in tests]
    quote, earlier = tests[0], (tests[1] if len(tests) > 1 else None)
    version_ids = {pk for t in tests for pk in (t.slice_profiles or {}).values() if isinstance(pk, int)}
    versions = SlicerProfileVersion.objects.select_related("profile").in_bulk(version_ids) if version_ids else {}
    ready = quote.status in (LithophaneQuote.Status.READY, LithophaneQuote.Status.EXPIRED) and quote.final_price
    def text(value):  # money and grams as strings, like every other answer
        return None if value is None else str(value)

    answer = {
        "token": str(quote.token), "status": quote.status, "est_price": text(quote.est_price),
        "final_grams": text(quote.final_grams), "final_minutes": quote.final_minutes,
        "final_price": text(quote.final_price),
        "sliced_3mf_url": storage.download_url(quote.sliced_3mf_key, 300) if quote.sliced_3mf_key else None,
        "failure_reason": quote.failure_reason, "created_at": quote.created_at,
        "slice_profiles": _profile_versions(quote.slice_profiles, versions),
        # the test before it, so a profile change shows as before/after (#239)
        "previous": None if earlier is None else {
            "status": earlier.status, "final_grams": text(earlier.final_grams),
            "final_minutes": earlier.final_minutes, "final_price": text(earlier.final_price),
            "slice_profiles": _profile_versions(earlier.slice_profiles, versions), "created_at": earlier.created_at},
    }
    if with_costs:
        answer["price_steps"] = None
        if ready:
            try:
                steps = {k: str(v) for k, v in quote_price(
                    grams=quote.final_grams, minutes=quote.final_minutes, parts=size).items()}
                # today's settings may give another price than the one stored at slice time: show steps only
                # while they still add up to it, so the panel never shows two prices that disagree
                if steps["suggested_price"] == str(quote.final_price):
                    answer["price_steps"] = steps
            except DomainError:
                pass
    return answer


# ---- checkout (docs/06 "POST /store/orders/") ------------------------------------------------------------------

WEBSITE = "website"
UNPAID_HOURS = 24  # a website order not paid by then is cancelled (docs/04)
RELEASE_GRACE_DAYS = 3  # ... and its photo kept this much longer, for a payment that arrives late


def gst_split(gross: Decimal, gst_pct: Decimal) -> tuple[Decimal, Decimal]:
    """(price before GST, GST) for a GST-inclusive price, as create_order records them (each rounded to
    0.01), so that price + GST equals `gross`; when no price hits it to the paisa, the closest one below."""
    from apps.sales.services import money

    if gst_pct <= 0:
        return money(gross), Decimal("0.00")
    rate = gst_pct / 100
    start = money(gross / (1 + rate))
    best = None
    for step in range(-3, 4):
        net = start + Decimal(step) / 100
        total = net + money(net * rate)
        if total == gross:
            return net, money(net * rate)
        if total < gross and (best is None or net > best):
            best = net
    return best, money(best * rate)


def _same_customer(customer, *, name, phone, email, address) -> bool:
    return (customer.name == name and customer.phone == phone and customer.email.lower() == email.lower()
            and customer.address_json == address)


def _website_customer(*, name, phone, email, address, account):
    """The account's active customer with exactly these details, else a new one of the account's (#337). A store
    endpoint never edits an existing customer: an order keeps the ship-to it was placed with."""
    from apps.sales import services as sales
    from apps.sales.models import Channel, Customer

    for customer in Customer.objects.filter(store_account=account, phone=phone, active=True).order_by("-id")[:20]:
        if _same_customer(customer, name=name, phone=phone, email=email, address=address):
            return customer
    return sales.create_customer(actor=None, name=name, phone=phone, email=email, address_json=address,
                                 source_channel=Channel.objects.get(code=WEBSITE), store_account=account)


def _contact() -> dict:
    from apps.core.services import store_contact

    return store_contact()


def _checkout_view(order) -> dict:
    customer = order.customer
    online = order.payment_mode != "offline"
    gateway_key = settings.RAZORPAY_KEY_ID if online and settings.PAYMENT_GATEWAY == "razorpay" else ""
    return {
        "order_no": order.order_no, "public_token": order.public_token, "status": order.status,
        "payment_status": order.payment_status, "total": order.total,
        "payment_mode": order.payment_mode or "razorpay", "contact": _contact(),
        "razorpay_order_id": order.payment_ref, "key_id": gateway_key,
        "amount": int(order.total * 100), "currency": "INR",
        "prefill": {"name": customer.name, "email": customer.email, "contact": customer.phone},
    }


def _open_payment(order_id):
    """Give the order its Razorpay order, once. Runs after the order is committed, so the gateway call (up
    to 10 s) holds only this order's row, never the order-number sequence; the lock keeps two calls for
    the same order from opening two Razorpay orders. A failure is 502 payment_unavailable and leaves the
    order without a `payment_ref`; placing it again opens it then."""
    from django.db import transaction

    from apps.sales import payments
    from apps.sales.models import SalesOrder

    with transaction.atomic():
        order = SalesOrder.objects.select_for_update().select_related("customer").get(pk=order_id)
        if not order.payment_ref:
            gateway_order = payments.create_payment_order(
                int(order.total * 100), order.order_no,
                {"order_no": order.order_no, "quote": order.channel_order_ref})
            order.payment_ref = gateway_order.id
            order.save(update_fields=["payment_ref", "updated_at"])
    return order


def order_ref(quote) -> str:
    """A website order's channel_order_ref: one order per quote, without the token (the customer's secret),
    which every staff role would otherwise see next to the order number. Q<id> for a lithophane quote, H<id> for
    a honeycomb quote."""
    from apps.honeycomb.models import HoneycombQuote

    return f"H{quote.pk}" if isinstance(quote, HoneycombQuote) else f"Q{quote.pk}"


def _existing_order(quote, details: dict, account):
    """The order a quote already became, for placing it again: only with the same details (so a quote token
    alone never shows whose order it is, and a changed address is not silently dropped) and only while it
    still waits for payment."""
    from apps.sales.models import SalesOrder

    order = (SalesOrder.objects.select_related("customer")
             .filter(channel__code=WEBSITE, channel_order_ref=order_ref(quote)).first())
    if order is None or order.status == SalesOrder.Status.CANCELLED:
        raise DomainError("order_cancelled", "This quote's order was cancelled; start a new quote",
                          {"status": order.status if order else None})
    if order.customer.store_account_id != account.pk or not _same_customer(order.customer, **details):
        raise DomainError("order_exists", "This quote is already ordered with other details. Please contact us "
                          "to change them.", {})
    if order.payment_status != SalesOrder.Payment.PENDING:
        raise DomainError("already_paid", "This order is already paid", {"public_token": str(order.public_token)})
    return order


def check_orderable(quote) -> None:
    """A quote can be ordered now: priced, its price accepted, not expired or ordered, its design still on sale
    (409 naming why). The caller holds the quote's lock. Shared by the single-quote order and the cart (#339)."""
    from apps.honeycomb import services as honeycomb
    from apps.honeycomb.models import HoneycombQuote

    from .models import LithophaneQuote

    S = LithophaneQuote.Status
    is_honeycomb = isinstance(quote, HoneycombQuote)
    if quote.status == S.ORDERED:
        raise DomainError("quote_ordered", "This quote is already ordered", {"status": quote.status})
    if quote.status == S.EXPIRED:
        raise DomainError("quote_expired", "This quote has expired; start a new one", {"status": quote.status})
    orderable = HoneycombQuote.Status.PRICED if is_honeycomb else S.READY
    if quote.status != orderable:
        raise DomainError("quote_not_ready", f"This quote is {quote.status}; it has no final price yet",
                          {"status": quote.status})
    if quote.price_accepted_at is None:
        raise DomainError("price_not_accepted", "Accept the final price before ordering",
                          {"final_price": str(quote.final_price)})
    if is_honeycomb:
        honeycomb.check_design_still_on_sale(quote)
    if not is_honeycomb and quote.design_id and not _published_designs().filter(pk=quote.design_id).exists():
        raise DomainError("design_unavailable", "This design is no longer on sale.", {"design": quote.design_id})
    if quote.final_price < 1:  # below Rs 1 no gateway takes it: the size is priced wrong
        raise DomainError("store_not_configured", "This quote cannot be paid online; please contact us",
                          {"final_price": str(quote.final_price)})


def quote_item(quote) -> dict:
    """The order line of an orderable quote (without the price)."""
    from apps.honeycomb.models import HoneycombQuote

    if isinstance(quote, HoneycombQuote):
        return {"product": quote.frame.product, "honeycomb_quote": quote}
    return {"product": quote.design or quote.size.product, "store_quote": quote}


def mark_ordered(quote) -> None:
    """The quote is ordered (the caller holds its lock): the same word for both kinds; a honeycomb keeps the
    preview the customer saw."""
    from django.utils import timezone

    from apps.honeycomb import services as honeycomb
    from apps.honeycomb.models import HoneycombQuote

    quote.status = "ordered"
    quote.consent_at = quote.consent_at or timezone.now()
    quote.save(update_fields=["status", "consent_at", "updated_at"])
    if isinstance(quote, HoneycombQuote):
        honeycomb.seal_client_preview(quote)


def place_store_order(*, quote_token, name, phone, email, address: dict, account) -> tuple[dict, bool]:
    """Turn a ready, accepted quote into a website order of the signed-in `account` (#337) and open its Razorpay
    order. The caller has checked Turnstile and photo consent. Returns (checkout details, created). Placing it again
    with the same quote and details returns the same order (channel_order_ref = order_ref(quote)); another account's
    is `order_exists`. The ship-to goes into the account's address book."""
    from . import accounts
    from django.db import transaction
    from django.utils import timezone

    from apps.core.services import get_decimal, store_payment_mode
    from apps.sales import services as sales
    from apps.sales.models import Channel, SalesOrder

    from .models import LithophaneQuote

    from apps.honeycomb import services as honeycomb
    from apps.honeycomb.models import HoneycombQuote

    S = LithophaneQuote.Status
    details = {"name": name, "phone": phone, "email": email, "address": address}
    # the quote kind is found by its token: a honeycomb piece or a lithophane; the order itself is the same
    is_honeycomb = HoneycombQuote.objects.filter(token=quote_token, is_test=False).exists()
    # an expiry is committed on its own, so the refusal below cannot undo it
    if is_honeycomb:
        honeycomb.refresh_quote(quote_token)
    else:
        _refresh_state(quote_token)
    created = False
    with transaction.atomic():
        from .models import StoreAccount

        # the account first, then the quote: the same lock order as the cart's checkout (#339)
        StoreAccount.objects.select_for_update().filter(pk=account.pk).first()
        quote = honeycomb.lock_for_order(quote_token) if is_honeycomb else _locked_quote(quote_token)
        if quote.status == S.ORDERED:
            order = _existing_order(quote, details, account)
            if (order.payment_mode != SalesOrder.Mode.OFFLINE and not order.payment_ref
                    and store_payment_mode() == SalesOrder.Mode.OFFLINE):
                # Razorpay never opened for it (gateway down) and the shop now takes payments by hand: no money
                # can have been taken online, so it becomes an offline order instead of failing again
                order = SalesOrder.objects.select_for_update().get(pk=order.pk)
                order.payment_mode = SalesOrder.Mode.OFFLINE
                order.save(update_fields=["payment_mode", "updated_at"])
                transaction.on_commit(lambda pk=order.pk: _queue_order_received(pk))
        else:
            check_orderable(quote)
            channel = Channel.objects.filter(code=WEBSITE).first()
            if channel is None or not channel.active:
                raise DomainError("store_not_configured", "The Website channel is missing or inactive",
                                  {"channel": WEBSITE})
            customer = _website_customer(**details, account=account)
            accounts.remember_address(account, name=name, phone=phone, address=address)
            gst_pct = get_decimal("store_gst_pct")
            net, _gst = gst_split(quote.final_price, gst_pct)
            item = quote_item(quote)
            order = sales.create_order(
                actor=None, channel=channel, customer=customer, channel_order_ref=order_ref(quote),
                shipping_fee=0, items=[{**item, "qty": 1, "unit_price": net, "gst_rate": gst_pct}])
            # how it is to be paid is fixed now: a later switch of store_payment_mode never changes it
            order.payment_mode = store_payment_mode()
            order.save(update_fields=["payment_mode", "updated_at"])
            mark_ordered(quote)
            created = True
            if order.payment_mode == SalesOrder.Mode.OFFLINE:
                transaction.on_commit(lambda pk=order.pk: _queue_order_received(pk))
    if order.payment_mode == SalesOrder.Mode.OFFLINE:
        return _checkout_view(SalesOrder.objects.select_related("customer").get(pk=order.pk)), created
    return _checkout_view(_open_payment(order.pk)), created


def _queue_order_received(order_pk) -> None:
    """After an offline order commits: tell the customer how payment works. Never fails the order."""
    from .tasks import send_order_received

    try:
        send_order_received.delay(order_pk)
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("apps.core.alerts").error(
            "Owner alert: the order-received email of order id %s could not be queued (%s); tell the customer",
            order_pk, type(exc).__name__)


def store_order_status(public_token) -> dict:
    from rest_framework.exceptions import NotFound

    from apps.sales.models import SalesOrder

    order = SalesOrder.objects.filter(public_token=public_token, channel__code=WEBSITE).first()
    if order is None:
        raise NotFound("Order not found.")
    offline_unpaid = (order.payment_mode == SalesOrder.Mode.OFFLINE
                      and order.payment_status == SalesOrder.Payment.PENDING
                      and order.status != SalesOrder.Status.CANCELLED)
    return {"order_no": order.order_no, "status": order.status, "payment_status": order.payment_status,
            "total": order.total, "placed_at": order.placed_at, "payment_mode": order.payment_mode or "razorpay",
            # how to pay, only while it is still to be paid by hand
            "contact": _contact() if offline_unpaid else None,
            "unpaid_days": _offline_unpaid_days() if offline_unpaid else None}


def _offline_unpaid_days() -> int:
    from apps.core.services import DEFAULTS, get_setting, parse_setting

    try:
        return int(parse_setting("store_offline_unpaid_days", get_setting("store_offline_unpaid_days")))
    except ValueError:
        return int(DEFAULTS["store_offline_unpaid_days"])


def cancel_unpaid_store_orders(now=None) -> dict:
    """Nightly: a website order still new and unpaid UNPAID_HOURS after it was placed (an offline one:
    store_offline_unpaid_days, 0 = never) is cancelled. The quote
    of a cancelled website order that never got lithophane units (unpaid, or refunded before production) is
    let go: `expired`, with RELEASE_GRACE_DAYS more before the quote purge deletes its photo and files, so
    staff can still make a late-paid order. Each order has its own transaction; safe to run again."""
    import datetime

    from django.db import transaction
    from django.db.models import Q
    from django.utils import timezone

    from apps.core import audit
    from apps.sales import services as sales
    from apps.sales.models import SalesOrder

    from .models import LithophaneQuote

    now = now or timezone.now()
    P, St = SalesOrder.Payment, SalesOrder.Status
    # online orders get UNPAID_HOURS; offline ones (paid by hand) store_offline_unpaid_days, 0 = never
    due = Q(placed_at__lte=now - datetime.timedelta(hours=UNPAID_HOURS)) & ~Q(payment_mode=SalesOrder.Mode.OFFLINE)
    offline_days = _offline_unpaid_days()
    if offline_days:
        due |= Q(payment_mode=SalesOrder.Mode.OFFLINE,
                 placed_at__lte=now - datetime.timedelta(days=offline_days))
    stale = list(SalesOrder.objects.filter(due, channel__code=WEBSITE, status=St.NEW, payment_status=P.PENDING)
                 .order_by("id").values_list("pk", flat=True))
    cancelled, failed = 0, []
    for order_id in stale:
        try:
            with transaction.atomic():
                order = SalesOrder.objects.select_for_update().get(pk=order_id)
                if order.status != St.NEW or order.payment_status != P.PENDING:
                    continue  # paid or handled meanwhile
                sales.cancel_order(actor=None, order_id=order_id)
            cancelled += 1
        except Exception as exc:  # noqa: BLE001 - one order must not stop the others
            failed.append(f"order {order_id}: {exc}")
    from apps.honeycomb.models import HoneycombQuote

    released = 0
    # a honeycomb quote of a cancelled order with no units made is let go the same way
    for quote_id in HoneycombQuote.objects.filter(
        status=HoneycombQuote.Status.ORDERED, order_items__order__channel__code=WEBSITE,
        order_items__order__status=St.CANCELLED, order_items__order__payment_status__in=[P.PENDING, P.REFUNDED],
        order_items__honeycomb_units__isnull=True,
    ).distinct().values_list("pk", flat=True):
        with transaction.atomic():
            locked = HoneycombQuote.objects.select_for_update().get(pk=quote_id)
            if locked.status != HoneycombQuote.Status.ORDERED:
                continue
            locked.status = HoneycombQuote.Status.EXPIRED
            locked.expires_at = now + datetime.timedelta(days=RELEASE_GRACE_DAYS)
            locked.save(update_fields=["status", "expires_at", "updated_at"])
            audit.log(None, "update", "honeycomb_honeycombquote", locked.pk, {"status": "ordered"},
                      {"status": "expired", "reason": "order cancelled before production"})
        released += 1
    quotes = list(LithophaneQuote.objects.filter(
        status=LithophaneQuote.Status.ORDERED, order_items__order__channel__code=WEBSITE,
        order_items__order__status=St.CANCELLED, order_items__order__payment_status__in=[P.PENDING, P.REFUNDED],
        order_items__lithophane_units__isnull=True,
    ).distinct().values_list("pk", flat=True))
    for quote_id in quotes:
        with transaction.atomic():
            locked = LithophaneQuote.objects.select_for_update().get(pk=quote_id)
            if locked.status != LithophaneQuote.Status.ORDERED:
                continue
            locked.status = LithophaneQuote.Status.EXPIRED
            locked.expires_at = now + datetime.timedelta(days=RELEASE_GRACE_DAYS)
            locked.save(update_fields=["status", "expires_at", "updated_at"])
            audit.log(None, "update", "store_lithophanequote", locked.pk, {"status": "ordered"},
                      {"status": "expired", "reason": "order cancelled before production"})
        released += 1
    if failed:
        logging.getLogger("apps.core.alerts").error(
            "Owner alert: %d unpaid website order(s) could not be cancelled: %s", len(failed), "; ".join(failed))
    return {"cancelled": cancelled, "released": released, "failed": len(failed)}


# ---- order confirmation email (docs/04 "Web lithophane order") -------------------------------------------------

ORDER_EMAILS = {
    # kind: (template, subject, what it is called in logs)
    "confirmation": ("order_confirmation", "Order {} is confirmed - Mr. ST Makes", "confirmation"),
    "received": ("order_received", "Order {} received: how to pay - Mr. ST Makes", "order-received email"),
}


def order_confirmation(order) -> dict | None:
    """The confirmation email of a paid website order."""
    return order_email(order, "confirmation")


def order_email(order, kind) -> dict | None:
    """A website order's email: {"to", "subject", "text", "html"}, or None (and logged) when there is nobody to
    send it to. `confirmation` once it is paid; `received` when an offline order is placed (how to pay)."""
    from django.template.loader import render_to_string

    template, subject, label = ORDER_EMAILS[kind]
    email = (order.customer.email or "").strip()
    if not email:
        log.warning("Order %s has no customer email; no %s sent", order.order_no, label)
        return None
    if not settings.STORE_PUBLIC_URL:
        logging.getLogger("apps.core.alerts").error(
            "Owner alert: STORE_PUBLIC_URL is not set, so the %s of order %s was not sent", label, order.order_no)
        return None
    from apps.catalog.models import Product

    items, photo, custom, printed = [], False, False, False
    print_days = design_print_days()
    for item in order.items.select_related("store_quote__size", "product", "honeycomb_quote"):
        size = item.store_quote.size if item.store_quote_id else None
        design = item.store_quote_id and item.store_quote.design_id
        name = (f"{item.product.name}, {size.name}" if design else f"Lithophane {size.name}") if size else item.product.name
        # what each line is (#363): in stock, or a ready-made design printed to order; a piece from the customer's
        # own photo says nothing. The order ships as one parcel, so `ships` below says when, for the whole order.
        ready_made = design or (item.honeycomb_quote_id and item.honeycomb_quote.sold_design_id)
        if item.product.tracking_level == Product.Tracking.BATCH:
            when = "in stock"
        elif ready_made:
            when, printed = "printed to order", True
        else:
            when, custom = "", True
        items.append({"name": name, "qty": item.qty, "addon": size.addon_name if size else "", "when": when})
        # the photo note only when the customer's own photo is in it (a cart may hold only stocked things, #339)
        photo = photo or bool(item.store_quote_id and not design) or bool(
            item.honeycomb_quote_id and not item.honeycomb_quote.sold_design_id)
    context = {
        "name": order.customer.name, "order_no": order.order_no, "items": items, "total": order.total, "photo": photo,
        "turnaround_days": _turnaround_days(), "custom": custom,
        "ships": _ships_when(custom=custom, printed=printed, print_days=print_days),
        "status_url": f"{settings.STORE_PUBLIC_URL}/orders/{order.public_token}",
    }
    if kind == "received":  # how to pay: only the offline order's email needs it
        context.update(_contact(), unpaid_days=_offline_unpaid_days())
    return {"to": email, "subject": subject.format(order.order_no),
            "text": render_to_string(f"store/email/{template}.txt", context),
            "html": render_to_string(f"store/email/{template}.html", context)}


def _days(n: int, unit="days") -> str:
    return f"{n} {unit[:-1] if n == 1 else unit}"


def _ships_when(*, custom: bool, printed: bool, print_days: int) -> str:
    """When the order ships, as one parcel (#363). Only pieces from the customer's own photo: the turnaround sentence
    in the template (empty here). All in stock: soon. Otherwise the longest wait of its lines."""
    if custom and not printed:
        return ""
    if not custom and not printed:
        return "It ships soon, from stock."
    if custom:  # a photo piece and a design printed to order: the longer of the two waits
        return (f"Your order ships together, in about "
                f"{_days(max(_turnaround_days(), print_days), 'working days')}.")
    return f"Your order ships together, within {_days(print_days)}."


def send_order_confirmation(order_id) -> str:
    """Send the paid confirmation. A mail server error propagates, so the task retries it."""
    return send_order_email(order_id, "confirmation")


def send_order_email(order_id, kind) -> str:
    """Send one of the ORDER_EMAILS. A mail server error propagates, so the task retries it."""
    from django.core.mail import EmailMultiAlternatives

    from apps.sales.models import SalesOrder

    order = SalesOrder.objects.select_related("customer").filter(pk=order_id, channel__code=WEBSITE).first()
    if order is None:
        return "missing"
    if kind == "received" and order.payment_status != SalesOrder.Payment.PENDING:
        return "skipped"  # paid before the mail went out: the confirmation says it all
    mail = order_email(order, kind)
    if mail is None:
        return "not_sent"
    message = EmailMultiAlternatives(mail["subject"], mail["text"], to=[mail["to"]])
    message.attach_alternative(mail["html"], "text/html")
    message.send()
    return "sent"


# ---- design slices (docs/06 "POST /products/{id}/slice-design/") ---------------------------------------------

def run_design_slice(slice_id, request=None) -> str:
    """Build a design's model at one size from its artwork, slice it and price it (the quote pipeline, with the
    artwork in place of a photo). Only the latest request's result is saved: "skipped" when the row is not
    `slicing` or a newer request came in (the run's file is deleted), else "ready" or "failed". Each run writes
    its own file, so a ready row's print file is never overwritten; the previous one goes after commit."""
    from django.db import transaction
    from django.utils import timezone

    from apps.catalog.models import DesignSlice
    from apps.core import storage
    from apps.production import lithophane_geometry as geo
    from apps.production.lithophane_geometry import GeometryError
    from apps.production.profiles import lithophane_profiles, version_ids
    from apps.production.slicer import SliceFailed, slice_stl
    from apps.sales.services import quote_price, steps_snapshot

    def current(row):
        return row is not None and row.status == DesignSlice.Status.SLICING and (
            request is None or row.slice_request == request)

    with transaction.atomic():
        row = (DesignSlice.objects.select_for_update().select_related("product", "size")
               .filter(pk=slice_id).first())
        if not current(row):
            return "skipped"
        request = row.slice_request
        row.slice_started_at = timezone.now()
        row.save(update_fields=["slice_started_at", "updated_at"])
    size, product = row.size, row.product
    result, reason = None, ""
    for attempt in range(1, SLICE_ATTEMPTS + 1):
        try:
            params = geometry_params(size)
            hm = geo.heightmap(storage.read_bytes(product.design_image_key), params, geo.DEFAULT_MM_PER_PX)
            profiles = lithophane_profiles(size)
            sliced = slice_stl(geo.to_stl(hm, params, standing=True), profiles=profiles)
            steps = quote_price(grams=sliced.grams, minutes=sliced.minutes, parts=size)
            price = steps["suggested_price"]
            key = storage.put_bytes(f"catalog/designs/{product.pk}/slices/{size.pk}-{request}.gcode.3mf",
                                    sliced.gcode_3mf, THREE_MF)
            result = {"grams": Decimal(str(sliced.grams)), "minutes": sliced.minutes, "suggested_price": price,
                      "price_steps": steps_snapshot(steps),
                      "sliced_3mf_key": key, "slice_profiles": version_ids(profiles),
                      "params": {"thickness": {"min_mm": str(size.min_thickness_mm),
                                               "max_mm": str(size.max_thickness_mm),
                                               "border_mm": str(size.border_mm)},
                                 "image": product.design_image_key}}
            break
        except Exception as exc:  # noqa: BLE001 - every failure is recorded on the slice
            reason = getattr(exc, "reason", "") or f"{type(exc).__name__}: {exc}"
            log.warning("Design %s at %s, slice attempt %s failed: %s", product.sku, size.name, attempt, reason)
            if isinstance(exc, (DomainError, GeometryError, SliceFailed, ValueError)):
                break  # the same input fails the same way again
    with transaction.atomic():
        row = DesignSlice.objects.select_for_update().get(pk=slice_id)
        if not (row.status == DesignSlice.Status.SLICING and row.slice_request == request):
            if result:
                _delete_quiet(result["sliced_3mf_key"])  # a newer request took over: this run's file is not used
            return "skipped"
        if result is None:
            row.status, row.failure_reason = DesignSlice.Status.FAILED, (reason or "Unknown error.")[:500]
            row.save(update_fields=["status", "failure_reason", "updated_at"])
            return "failed"
        old_file = row.sliced_3mf_key
        try:
            # priced again under the lock: a bill of materials or component cost changed while it sliced is
            # counted (re-pricing skips slices that are not ready yet; #320)
            steps = quote_price(grams=result["grams"], minutes=result["minutes"], parts=size)
            result["suggested_price"], result["price_steps"] = steps["suggested_price"], steps_snapshot(steps)
        except DomainError:
            pass  # the price worked out when it sliced stands
        for field, value in result.items():
            setattr(row, field, value)
        row.status, row.failure_reason = DesignSlice.Status.READY, ""
        row.save()
        if old_file and old_file != row.sliced_3mf_key:
            storage.delete_after_commit(old_file)
    return "ready"


def fail_stuck_design_slices(product_id) -> int:
    """A design slice still `slicing` long after it began (STUCK_MINUTES), or never begun after QUEUE_HOURS, will not
    finish (the worker died or never got it): it is `failed` with a reason, and the Owner is told. Run on read."""
    import datetime

    from django.db import transaction
    from django.db.models import Q
    from django.utils import timezone

    from apps.catalog.models import DesignSlice

    now = timezone.now()
    stuck = (Q(slice_started_at__lte=now - datetime.timedelta(minutes=STUCK_MINUTES))
             | Q(slice_started_at__isnull=True, updated_at__lte=now - datetime.timedelta(hours=QUEUE_HOURS)))
    failed = 0
    with transaction.atomic():
        for row in (DesignSlice.objects.select_for_update().select_related("product", "size")
                    .filter(stuck, product_id=product_id, status=DesignSlice.Status.SLICING)):
            row.status = DesignSlice.Status.FAILED
            row.failure_reason = ("The slice did not finish." if row.slice_started_at
                                  else "The slicer never started this slice.")
            row.slice_request += 1  # a late run must not save over this
            row.save(update_fields=["status", "failure_reason", "slice_request", "updated_at"])
            logging.getLogger("apps.core.alerts").error(
                "Owner alert: design %s at %s: %s Is the slicer worker running?",
                row.product.sku, row.size.name, row.failure_reason)
            failed += 1
    return failed


# ---- ready-made designs in the store (docs/06 "GET /store/designs/") --------------------------------------------

def _published_designs():
    from apps.catalog.models import Product

    return Product.objects.filter(is_design=True, store_published=True, active=True, deleted_at__isnull=True)


def _sellable_slices(design_ids):
    from apps.catalog.models import DesignSlice

    return (DesignSlice.objects.filter(product_id__in=design_ids, status=DesignSlice.Status.READY, size__active=True)
            .select_related("size", "stock_product").order_by("size__sort_order", "size_id"))


def store_designs() -> list:
    """The designs on sale, each with its price per size it is ready at (override, else suggested). No costs."""
    from apps.catalog.services import store_order
    from apps.core import storage
    from apps.inventory.services import available_by_product

    designs = list(_published_designs().exclude(design_image_key="").order_by(*store_order()))
    by_design = {}
    for row in _sellable_slices([d.pk for d in designs]):
        by_design.setdefault(row.product_id, []).append(row)
    # printed ahead (#362): read live; a size with none in stock is printed to order
    sellable_stock = {r.stock_product_id for rows in by_design.values() for r in rows
                      if r.stock_product_id and r.stock_product.active and r.stock_product.deleted_at is None}
    on_hand = available_by_product(sellable_stock)
    print_days = design_print_days()

    def stock(row):
        left = on_hand.get(row.stock_product_id, 0) if row.stock_product_id in sellable_stock else 0
        return {"sku": row.stock_product.sku, "available": left} if left > 0 else None

    out = []
    for design in designs:
        rows = by_design.get(design.pk)
        if not rows:
            continue
        out.append({
            "id": design.pk, "name": design.name, "description": design.store_description,
            "image_url": storage.download_url(design.design_image_key, 300),
            "sizes": [{"size": {"id": r.size_id, "name": r.size.name, "width_mm": r.size.width_mm,
                                "height_mm": r.size.height_mm, "orientation": r.size.orientation,
                                "addon_name": r.size.addon_name},
                       "price": r.price, "stock": stock(r)} for r in rows],
            "print_days": print_days,
        })
    return out


def create_design_quote(*, design_id, size_id):
    """A quote for a ready-made design at one size, `ready` at once: the slice's price and print file, and a copy
    of the artwork as its photo, all under the quote's own folder, so ordering, units and retention work as for a
    photo quote. 404 unless the design is on sale and ready at that size. The caller has checked Turnstile. The
    files are read before and written outside the database transaction; a failure deletes what was written."""
    import datetime
    import uuid

    from django.db import transaction
    from django.utils import timezone
    from rest_framework.exceptions import NotFound

    from apps.core import storage

    from .models import LithophaneQuote

    design = _published_designs().exclude(design_image_key="").filter(pk=design_id).first()
    row = _sellable_slices([design.pk]).filter(size_id=size_id).first() if design else None
    if row is None or not row.sliced_3mf_key:
        raise NotFound("This design is not on sale at this size.")
    artwork, print_file = storage.read_bytes(design.design_image_key), storage.read_bytes(row.sliced_3mf_key)
    token = uuid.uuid4()
    folder = f"store/quotes/{token}/checked"
    ext = design.design_image_key.rsplit(".", 1)[-1].lower()
    written = []
    try:
        written.append(storage.put_bytes(f"{folder}/photo.{ext}", artwork, _content_type(f"photo.{ext}")))
        written.append(storage.put_bytes(f"{folder}/{SLICED_FILE}", print_file, THREE_MF))
        now = timezone.now()
        with transaction.atomic():
            # no photo of theirs, so no photo consent is recorded: checkout records it for the order
            return LithophaneQuote.objects.create(
                token=token, size=row.size, design=design,
                params={"design": design.pk, "thickness": (row.params or {}).get("thickness")},
                est_grams=row.grams, est_minutes=row.minutes, est_price=row.price,
                final_grams=row.grams, final_minutes=row.minutes, final_price=row.price,
                price_steps=dict(row.price_steps or {}),
                status=LithophaneQuote.Status.READY, price_accepted_at=now,
                photo_key=written[0], sliced_3mf_key=written[1], slice_profiles=dict(row.slice_profiles or {}),
                expires_at=now + datetime.timedelta(days=QUOTE_DAYS))
    except Exception:
        for key in written:
            _delete_quiet(key)
        raise


# ---- the store home page (docs/06 "GET /store/home/", "/store-showcase/"; #300) ------------------------------------

SHOWCASE_FIELDS = ("title", "text", "link", "badge", "sort", "active")
SHOWCASE_IMAGE_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
HOME_LINK_SECONDS = 300


def _showcase_snapshot(item) -> dict:
    return {f: getattr(item, f) for f in SHOWCASE_FIELDS}


def _clean_showcase(changes: dict) -> dict:
    import re
    import unicodedata

    out = dict(changes)
    for field in ("title", "text"):
        if field in out:
            out[field] = " ".join(unicodedata.normalize("NFC", out[field] or "").split())
    if "title" in out and not out["title"]:
        raise DomainError("validation_error", "Some inputs are not valid", {"title": ["This field may not be blank."]},
                          status_code=400)
    if "link" in out:
        link = (out["link"] or "").strip()
        # a path in this store only: never another site, so a card cannot send customers away
        if link and not re.fullmatch(r"/(?!/)[A-Za-z0-9\-._~/?=&%#]*", link):
            raise DomainError("validation_error", "Some inputs are not valid",
                              {"link": ["Use a path in the store, e.g. /photo/honeycomb, or leave it empty."]},
                              status_code=400)
        out["link"] = link
    return out


@transaction.atomic
def create_showcase(*, actor, **values):
    from apps.core import audit

    from .models import StoreShowcase

    item = StoreShowcase(**_clean_showcase({"title": "", **values}))
    item.save()
    audit.log(actor, "create", "store_showcase", item.pk, None, _showcase_snapshot(item))
    return item


def _locked_showcase(item_id):
    from rest_framework.exceptions import NotFound

    from .models import StoreShowcase

    item = StoreShowcase.objects.select_for_update().filter(pk=item_id).first()
    if item is None:
        raise NotFound("Showcase item not found.")
    return item


@transaction.atomic
def update_showcase(*, actor, item_id, **changes):
    from apps.core import audit

    item = _locked_showcase(item_id)
    before = _showcase_snapshot(item)
    for field, value in _clean_showcase(changes).items():
        if field in SHOWCASE_FIELDS:
            setattr(item, field, value)
    item.save()
    after = _showcase_snapshot(item)
    changed = [k for k in after if before[k] != after[k]]
    if changed:
        audit.log(actor, "update", "store_showcase", item.pk, {k: before[k] for k in changed},
                  {k: after[k] for k in changed})
    return item


@transaction.atomic
def start_showcase_image(*, actor, item_id, content_type) -> tuple:
    """New picture, step 1: a pending key and a signed link to PUT the file to; the current picture stays."""
    import secrets

    from apps.core import audit, storage

    if content_type not in SHOWCASE_IMAGE_TYPES:
        raise DomainError("validation_error", "Unsupported image type.",
                          {"content_type": [f"Must be one of {', '.join(sorted(SHOWCASE_IMAGE_TYPES))}."]},
                          status_code=400)
    item = _locked_showcase(item_id)
    storage.delete_after_commit(item.image_pending_key)
    item.image_pending_key = f"store/showcase/{item.pk}/{secrets.token_hex(8)}.{SHOWCASE_IMAGE_TYPES[content_type]}"
    item.save(update_fields=["image_pending_key", "updated_at"])
    audit.log(actor, "update", "store_showcase", item.pk, {}, {"image": "upload started"})
    return item, storage.upload_url(item.image_pending_key, content_type)


@transaction.atomic
def confirm_showcase_image(*, actor, item_id):
    """Step 2: the uploaded file becomes the picture; the old one is deleted after commit."""
    from apps.core import audit, storage

    item = _locked_showcase(item_id)
    if not item.image_pending_key:
        raise DomainError("no_pending_image", "Ask for an upload link first.", {})
    if not storage.exists(item.image_pending_key):
        raise DomainError("image_missing", "The new picture has not arrived; upload it again.", {})
    storage.delete_after_commit(item.image_key)
    replaced = bool(item.image_key)
    item.image_key, item.image_pending_key = item.image_pending_key, ""
    item.save(update_fields=["image_key", "image_pending_key", "updated_at"])
    audit.log(actor, "update", "store_showcase", item.pk, {}, {"image": "replaced" if replaced else "added"})
    return item


def showcase_queryset():
    from django.db.models import Case, IntegerField, Value, When

    from .models import StoreShowcase

    unplaced = Case(When(sort=0, then=Value(1)), default=Value(0), output_field=IntegerField())
    return StoreShowcase.objects.order_by(unplaced, "sort", "title", "id")


def store_home() -> dict:
    """The home page: `featured`, the designs the Owner picked for Trending, both kinds, by position (1, 2, ...,
    then 0 = none) then name, each with its lowest price; and `showcase`, the active workshop cards by position.
    Only what is on sale; no costs, no keys."""
    from apps.catalog.services import store_order
    from apps.core import storage
    from apps.honeycomb import services as honeycomb

    featured = []
    designs = list(_published_designs().filter(store_featured=True).exclude(design_image_key="")
                   .order_by(*store_order()))
    by_design = {}
    for row in _sellable_slices([d.pk for d in designs]):
        by_design.setdefault(row.product_id, []).append(row.price)
    for design in designs:
        prices = by_design.get(design.pk)
        if prices:
            featured.append({"kind": "lithophane", "id": design.pk, "name": design.name,
                             "description": design.store_description,
                             "image_url": storage.download_url(design.design_image_key, HOME_LINK_SECONDS),
                             "from_price": str(min(prices)), "_sort": design.store_sort})
    for design in honeycomb.store_designs(featured_only=True):
        featured.append({"kind": "honeycomb", "id": design["id"], "name": design["name"], "style": design["style"],
                         "description": design["description"], "image_url": design["image_url"],
                         "from_price": min((f["price"] for f in design["frames"]), key=Decimal),
                         "_sort": design["sort"]})
    featured.sort(key=lambda d: (d["_sort"] == 0, d["_sort"], d["name"].lower(), d["kind"], d["id"]))
    for d in featured:
        del d["_sort"]
    showcase = [{"id": item.pk, "title": item.title, "text": item.text, "link": item.link or None,
                 "badge": item.badge,
                 "image_url": storage.download_url(item.image_key, HOME_LINK_SECONDS) if item.image_key else None}
                for item in showcase_queryset().filter(active=True)]
    return {"featured": featured, "showcase": showcase}
