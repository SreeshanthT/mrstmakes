"""Idempotency-Key support for action endpoints (docs/06-api-design.md, "Retries").

    class OrderViewSet(...):
        @action(detail=True, methods=["post"])
        @idempotent
        def confirm(self, request, pk=None): ...

Without the header the action runs as usual. With it, the first 2xx response is stored for 24 hours
and replayed for a repeat of the same request by the same user; the same key with a different
request is refused with 409 `idempotency_key_reused`. Errors are not stored, so they can be retried.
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
TTL = timedelta(hours=24)
MAX_KEY_LENGTH = IdempotencyKey._meta.get_field("key").max_length


def request_hash(request) -> str:
    data = request.data
    if hasattr(data, "lists"):  # QueryDict from a form post
        data = dict(data.lists())
    body = json.dumps(data, sort_keys=True, default=str)
    raw = f"{request.method}\n{request.get_full_path()}\n{body}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _live(user, key):
    return IdempotencyKey.objects.filter(user=user, key=key, created_at__gte=timezone.now() - TTL).first()


def _replay(stored, digest):
    if stored.request_hash != digest:
        raise DomainError(
            "idempotency_key_reused", "This Idempotency-Key was already used for a different request",
            {"key": stored.key},
        )
    return Response(stored.response_body, status=stored.response_status, headers={REPLAY_HEADER: "true"})


def idempotent(view_method):
    @functools.wraps(view_method)
    def wrapper(self, request, *args, **kwargs):
        key = request.headers.get(HEADER)
        if not key:
            return view_method(self, request, *args, **kwargs)
        if len(key) > MAX_KEY_LENGTH:
            raise ValidationError({HEADER: [f"At most {MAX_KEY_LENGTH} characters."]})

        user, digest = request.user, request_hash(request)
        stored = _live(user, key)
        if stored is not None:
            return _replay(stored, digest)
        # An expired key may be reused for a new request.
        IdempotencyKey.objects.filter(user=user, key=key, created_at__lt=timezone.now() - TTL).delete()

        try:
            with transaction.atomic():
                response = view_method(self, request, *args, **kwargs)
                if 200 <= response.status_code < 300:
                    IdempotencyKey.objects.create(
                        user=user, key=key, method=request.method, path=request.get_full_path()[:300],
                        request_hash=digest, response_status=response.status_code,
                        response_body=json.loads(JSONRenderer().render(response.data) or b"{}"),
                    )
        except IntegrityError:
            # A concurrent request with the same key won; our work was rolled back. Answer as it did.
            stored = _live(user, key)
            if stored is None:
                raise
            return _replay(stored, digest)
        return response

    return wrapper


def purge_expired_keys(now=None) -> int:
    """Delete keys older than 24 hours. Run daily (Celery beat, see the Celery issue)."""
    deleted, _ = IdempotencyKey.objects.filter(created_at__lt=(now or timezone.now()) - TTL).delete()
    return deleted
