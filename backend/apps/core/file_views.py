"""Serves local storage links (development and tests; production uses S3 presigned URLs).

Like a presigned URL, the signed token is the permission: it names the key, the action
(get or put), the content type for uploads, and its own lifetime. No token, a bad one, an
expired one or a mismatch is refused with the shared error shape.
"""
from django.conf import settings
from django.core import signing
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from . import storage
from .exceptions import DomainError

MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # the largest link upload is a 10 MB store photo


def _error(status, code, message):
    return JsonResponse({"error": {"code": code, "message": message, "fields": {}}}, status=status)


def _declared_length(request) -> int:
    try:
        return int(request.META.get("CONTENT_LENGTH") or 0)
    except ValueError:
        return 0


@csrf_exempt
@require_http_methods(["GET", "PUT"])
def local_file_view(request, key):
    if getattr(settings, "AWS_STORAGE_BUCKET", ""):
        return _error(404, "not_found", "Files are served from S3")
    backend = storage.LocalStorage()
    try:
        payload = backend.verify_token(request.GET.get("token", ""))
    except signing.SignatureExpired:
        return _error(403, "link_expired", "This link has expired")
    except signing.BadSignature:
        return _error(403, "bad_link", "This link is not valid")
    action = "put" if request.method == "PUT" else "get"
    if payload.get("key") != key or payload.get("action") != action:
        return _error(403, "bad_link", "This link is not valid for this file or method")
    try:
        if action == "put":
            if request.content_type != payload.get("content_type"):
                return _error(403, "bad_link", "Content-Type does not match the upload link")
            declared = _declared_length(request)
            if declared <= 0:  # no Content-Length (chunked) would otherwise store an empty file
                return _error(411, "length_required", "Send the file with its Content-Length")
            if declared > MAX_UPLOAD_BYTES:
                return _error(413, "file_too_large", "File is too large")
            # Read the stream, not request.body: its DATA_UPLOAD_MAX_MEMORY_SIZE (2.5 MB, meant for form
            # posts) would refuse photos. The WSGI stream stops at the declared length, so this is capped.
            backend.put_bytes(key, request.read(), request.content_type)
            return HttpResponse(status=200)
        return HttpResponse(backend.read_bytes(key), content_type="application/octet-stream")
    except DomainError as exc:
        return _error(exc.status_code, exc.code, exc.message)
