"""Public store rules (docs/06 "Public store API"). Pricing, orders and lithophane units use the other
apps' services; this app holds only what is particular to anonymous customers."""
from __future__ import annotations

import json
import logging
import urllib.parse
import urllib.request

from django.conf import settings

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
