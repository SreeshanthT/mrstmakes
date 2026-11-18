"""Idempotency-Key support for action endpoints (docs/06-api-design.md, "Retries").

    class OrderViewSet(...):
        @action(detail=True, methods=["post"])
        @idempotent
        def confirm(self, request, pk=None): ...

Without the header the action runs as usual. With it:

1. The key is claimed first (a committed row with no response yet), so a retry that arrives while
   the first call is still running is refused with 409 `idempotency_key_in_progress` instead of
   running the action (and any carrier call) a second time.
2. The action runs; its DB work and the stored 2xx response commit together.
3. A repeat within 24 hours by the same user replays the stored response (header
   `Idempotent-Replayed: true`). The same key with a different request gets 409
   `idempotency_key_reused`. Errors are not stored: the claim is released so the call can be retried.

A claim left without a response for STALE_CLAIM (the worker died mid-call) may be taken over.
"""
import functools
import hashlib
import json
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from .exceptions import DomainError
from .models import IdempotencyKey

HEADER = "Idempotency-Key"
REPLAY_HEADER = "Idempotent-Replayed"
REPLAYED_HEADERS = ("Location",)
TTL = timedelta(hours=24)
STALE_CLAIM = timedelta(minutes=5)
MAX_KEY_LENGTH = IdempotencyKey._meta.get_field("key").max_length


def request_hash(request) -> str:
    data = request.data
    if hasattr(data, "lists"):  # QueryDict from a form post
        data = dict(data.lists())
    query = sorted(request.query_params.lists())
    raw = json.dumps([request.method, request.path, query, data], sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def _answer_from(stored, digest):
    """Answer a repeat from an existing row: refuse, report in progress, or replay."""
    if stored.request_hash != digest:
        raise DomainError(
            "idempotency_key_reused", "This Idempotency-Key was already used for a different request",
            {"key": stored.key},
        )
    if stored.response_status is None:
        raise DomainError(
            "idempotency_key_in_progress", "The first request with this Idempotency-Key is still running; retry shortly",
            {"key": stored.key},
        )
    headers = {**stored.response_headers, REPLAY_HEADER: "true"}
    return Response(stored.response_body, status=stored.response_status, headers=headers)


def _claim(user, key, digest, request):
    """Insert the claim row in its own committed transaction. Returns (row, None) or (None, existing)."""
    now = timezone.now()
    # Free the key if its row expired, or if a claim was abandoned by a crashed worker.
    IdempotencyKey.objects.filter(user=user, key=key, created_at__lt=now - TTL).delete()
    IdempotencyKey.objects.filter(
        user=user, key=key, response_status__isnull=True, created_at__lt=now - STALE_CLAIM
    ).delete()
    try:
        with transaction.atomic():
            row = IdempotencyKey.objects.create(
                user=user, key=key, method=request.method, path=request.path[:300], request_hash=digest
            )
        return row, None
    except IntegrityError:
        return None, IdempotencyKey.objects.get(user=user, key=key)


def idempotent(view_method):
    @functools.wraps(view_method)
    def wrapper(self, request, *args, **kwargs):
        key = request.headers.get(HEADER)
        if not key:
            return view_method(self, request, *args, **kwargs)
        if len(key) > MAX_KEY_LENGTH:
            raise ValidationError({HEADER: [f"At most {MAX_KEY_LENGTH} characters."]})

        user, digest = request.user, request_hash(request)
        claim, existing = _claim(user, key, digest, request)
        if existing is not None:
            return _answer_from(existing, digest)

        try:
            with transaction.atomic():  # the action's DB work and the stored response commit together
                response = view_method(self, request, *args, **kwargs)
                if 200 <= response.status_code < 300:
                    claim.response_status = response.status_code
                    claim.response_body = (
                        json.loads(JSONRenderer().render(response.data)) if response.data is not None else None
                    )
                    claim.response_headers = {h: response[h] for h in REPLAYED_HEADERS if h in response}
                    claim.save(update_fields=["response_status", "response_body", "response_headers"])
        except BaseException:
            claim.delete()  # not stored: the caller may retry with the same key
            raise
        if claim.response_status is None:
            claim.delete()
        return response

    return wrapper


def purge_expired_keys(now=None) -> int:
    """Delete keys older than 24 hours. Run daily (Celery beat, see the Celery issue)."""
    deleted, _ = IdempotencyKey.objects.filter(created_at__lt=(now or timezone.now()) - TTL).delete()
    return deleted
