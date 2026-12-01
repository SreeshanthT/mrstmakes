"""Public store rules (docs/06 "Public store API"). Pricing, orders and lithophane units use the other
apps' services; this app holds only what is particular to anonymous customers."""
from __future__ import annotations

import json
import logging
import urllib.parse
import urllib.request

from decimal import Decimal

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Max

from apps.core.exceptions import DomainError

SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
FAKE_TOKEN = "test-pass"  # accepted only when TURNSTILE_ALLOW_FAKE (on by default with DEBUG)
log = logging.getLogger(__name__)


def verify_turnstile(token, ip: str | None) -> None:
    """Check a Cloudflare Turnstile token, or raise 400 captcha_failed. Any doubt is a refusal:
    a missing secret, a network error or an unreadable answer refuse the request."""
    token = token if isinstance(token, str) else ""
    if not token or len(token) > 2048:
        raise _failed()
    if token == FAKE_TOKEN and settings.TURNSTILE_ALLOW_FAKE and not settings.TURNSTILE_SECRET:
        return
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
MID_GREY = 128  # a uniform mid-grey photo: the "from" price, since a real photo has more detail and prints longer


def lithophane_options() -> dict:
    """The active sizes in store order with a "from" price each, the turnaround and the currency.
    Cached; the key holds a fingerprint of sizes, settings and tariffs, so any change shows at once."""
    key = f"store:lithophane-options:{_fingerprint()}"
    answer = cache.get(key)
    if answer is None:
        answer = _build_options()
        cache.set(key, answer, OPTIONS_CACHE_SECONDS)
    return answer


def _fingerprint() -> str:
    from apps.catalog.models import LithophaneSize, Printer
    from apps.core.models import ElectricityTariff, Setting
    from apps.sales.models import Channel

    parts = []
    for model in (LithophaneSize, Setting, ElectricityTariff, Printer, Channel):
        agg = model.objects.aggregate(n=Count("pk"), at=Max("updated_at"))
        parts.append(f"{agg['n']}@{agg['at'].timestamp() if agg['at'] else 0}")
    return "-".join(parts)


def _build_options() -> dict:
    from apps.catalog.models import LithophaneSize
    from apps.core.services import get_setting

    sizes = []
    for size in LithophaneSize.objects.filter(active=True).order_by("sort_order", "id"):
        sizes.append({
            "id": size.pk, "name": size.name, "width_mm": size.width_mm, "height_mm": size.height_mm,
            "orientation": size.orientation, "min_thickness_mm": size.min_thickness_mm,
            "max_thickness_mm": size.max_thickness_mm, "border_mm": size.border_mm,
            "addon_name": size.addon_name, "addon_price": size.addon_price, "from_price": _from_price(size),
        })
    return {"sizes": sizes, "turnaround_days": int(get_setting("lithophane_turnaround_days", "7")),
            "currency": "INR"}


def geometry_params(size):
    from apps.production.lithophane_geometry import LithophaneParams

    return LithophaneParams(width_mm=float(size.width_mm), height_mm=float(size.height_mm),
                            min_mm=float(size.min_thickness_mm), max_mm=float(size.max_thickness_mm),
                            border_mm=float(size.border_mm))


def _from_price(size) -> Decimal | None:
    """The quote for a mid-grey panel of this size, add-on included; None while the store cannot quote
    (no pricing printer or store channel, or a bad setting): the list still shows."""
    import io

    from PIL import Image

    from apps.production import lithophane_geometry as geo
    from apps.production.services import estimate_lithophane
    from apps.sales.services import quote_price

    params = geometry_params(size)
    buf = io.BytesIO()
    Image.new("L", (64, 64), MID_GREY).save(buf, "PNG")
    stats = geo.stats(geo.heightmap(buf.getvalue(), params), params)
    try:
        estimate = estimate_lithophane(volume_mm3=stats["volume_mm3"], height_mm=size.height_mm,
                                       detail_mm=stats["detail_mm"])
        return quote_price(grams=estimate["grams"], minutes=estimate["minutes"],
                           extras=size.addon_price)["suggested_price"]
    except DomainError:
        log.warning("No store price for size %s", size.pk, exc_info=True)
        return None
