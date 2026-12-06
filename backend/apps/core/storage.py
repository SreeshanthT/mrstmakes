"""File storage. Other apps store and link files only through these functions.

The database keeps keys (for example `lithophane/42/photo.jpg`); files never go into it.
With AWS_STORAGE_BUCKET set, files live in S3 and links are presigned URLs. Without it,
files live under MEDIA_ROOT and links are MEDIA_URL/<key>?token=..., served by
`local_file_view` (wired in mstmakes/urls.py only when no bucket is set), which checks the
signed, expiring token exactly like S3 checks a presigned URL. Development and tests need no
AWS credentials.
"""
import re
from pathlib import Path
from urllib.parse import quote, urlencode

from django.conf import settings
from django.core import signing

from .exceptions import DomainError

# Letters, digits, dot, dash, underscore and "/" between segments. No ":" (Windows drives,
# NTFS streams), no backslash, no "..", ".", or empty segments.
SAFE_KEY = re.compile(r"^[A-Za-z0-9._\-]+(/[A-Za-z0-9._\-]+)*$")


def link_lifetime() -> int:
    return int(getattr(settings, "STORAGE_LINK_SECONDS", 600))


def validate_key(key: str) -> str:
    """Keys are relative paths of safe characters, so they can never escape the bucket or MEDIA_ROOT."""
    if not key or len(key) > 300 or not SAFE_KEY.match(key) or any(p in (".", "..") for p in key.split("/")):
        raise DomainError("invalid_key", "Not a valid storage key", {"key": key}, status_code=400)
    return key


def _lifetime(expires) -> int:
    expires = link_lifetime() if expires is None else int(expires)
    if expires <= 0:
        raise DomainError("invalid_expiry", "Link lifetime must be at least one second", {"expires": expires}, 400)
    return expires


def _not_found(key):
    return DomainError("file_not_found", "No file is stored under this key", {"key": key}, status_code=404)


class LocalStorage:
    """Files under MEDIA_ROOT; links are MEDIA_URL/<key>?token=<signed key, action, type and lifetime>."""

    salt = "mstmakes.storage"

    def __init__(self, root=None, base_url=None):
        self.root = Path(root or settings.MEDIA_ROOT)
        self.base_url = base_url or settings.MEDIA_URL

    def _path(self, key) -> Path:
        root = self.root.resolve()
        path = (root / validate_key(key)).resolve()
        if not path.is_relative_to(root):  # second line of defence after validate_key
            raise DomainError("invalid_key", "Not a valid storage key", {"key": key}, status_code=400)
        return path

    def _link(self, key, action, expires, content_type=""):
        token = signing.TimestampSigner(salt=self.salt).sign_object(
            {"key": key, "action": action, "content_type": content_type, "expires": expires}
        )
        return f"{self.base_url}{quote(key)}?{urlencode({'token': token})}"

    def verify_token(self, token) -> dict:
        """Check a local link's token against the lifetime it was issued with.

        Raises signing.BadSignature (or its subclass SignatureExpired).
        """
        signer = signing.TimestampSigner(salt=self.salt)
        payload = signer.unsign_object(token)  # signature first, so `expires` can be trusted
        signer.unsign_object(token, max_age=payload["expires"])
        return payload

    def upload_url(self, key, content_type, expires):
        return self._link(validate_key(key), "put", expires, content_type)

    def download_url(self, key, expires):
        return self._link(validate_key(key), "get", expires)

    def put_bytes(self, key, data, content_type):
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def read_bytes(self, key) -> bytes:
        try:
            return self._path(key).read_bytes()
        except (FileNotFoundError, IsADirectoryError):
            raise _not_found(key)

    def read_head(self, key, limit) -> bytes:
        try:
            with self._path(key).open("rb") as fh:
                return fh.read(limit)
        except (FileNotFoundError, IsADirectoryError):
            raise _not_found(key)

    def exists(self, key) -> bool:
        return self._path(key).is_file()

    def size(self, key) -> int:
        try:
            path = self._path(key)
            if not path.is_file():
                raise FileNotFoundError(key)
            return path.stat().st_size
        except FileNotFoundError:
            raise _not_found(key)

    def delete(self, key):
        self._path(key).unlink(missing_ok=True)

    def delete_folder(self, prefix):
        import shutil

        path = self._path(prefix.rstrip("/"))
        if path.is_dir():
            shutil.rmtree(path)


class S3Storage:
    def __init__(self, bucket=None, client=None):
        self.bucket = bucket or settings.AWS_STORAGE_BUCKET
        self._client = client

    @property
    def client(self):
        if self._client is None:
            import boto3

            self._client = boto3.client(
                "s3",
                region_name=settings.AWS_REGION or None,
                aws_access_key_id=settings.AWS_ACCESS_KEY_ID or None,
                aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY or None,
                endpoint_url=settings.AWS_S3_ENDPOINT_URL or None,
            )
        return self._client

    @staticmethod
    def _missing(exc) -> bool:
        return exc.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound")

    def upload_url(self, key, content_type, expires):
        return self.client.generate_presigned_url(
            "put_object",
            Params={"Bucket": self.bucket, "Key": validate_key(key), "ContentType": content_type},
            ExpiresIn=expires,
        )

    def download_url(self, key, expires):
        return self.client.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": validate_key(key)}, ExpiresIn=expires
        )

    def put_bytes(self, key, data, content_type):
        self.client.put_object(Bucket=self.bucket, Key=validate_key(key), Body=data, ContentType=content_type)

    def read_bytes(self, key) -> bytes:
        from botocore.exceptions import ClientError

        try:
            return self.client.get_object(Bucket=self.bucket, Key=validate_key(key))["Body"].read()
        except ClientError as exc:
            if self._missing(exc):
                raise _not_found(key)
            raise

    def read_head(self, key, limit) -> bytes:
        from botocore.exceptions import ClientError

        try:
            body = self.client.get_object(Bucket=self.bucket, Key=validate_key(key))["Body"]
        except ClientError as exc:
            if self._missing(exc):
                raise _not_found(key)
            raise
        try:
            return body.read(limit)  # streamed: the rest is never downloaded
        finally:
            body.close()

    def exists(self, key) -> bool:
        from botocore.exceptions import ClientError

        try:
            self.client.head_object(Bucket=self.bucket, Key=validate_key(key))
            return True
        except ClientError as exc:
            if self._missing(exc):
                return False
            raise

    def size(self, key) -> int:
        from botocore.exceptions import ClientError

        try:
            return int(self.client.head_object(Bucket=self.bucket, Key=validate_key(key))["ContentLength"])
        except ClientError as exc:
            if self._missing(exc):
                raise _not_found(key)
            raise

    def delete(self, key):
        self.client.delete_object(Bucket=self.bucket, Key=validate_key(key))

    def delete_folder(self, prefix):
        prefix = validate_key(prefix.rstrip("/")) + "/"
        token = None
        while True:
            page = self.client.list_objects_v2(Bucket=self.bucket, Prefix=prefix,
                                               **({"ContinuationToken": token} if token else {}))
            keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
            if keys:
                self.client.delete_objects(Bucket=self.bucket, Delete={"Objects": keys, "Quiet": True})
            if not page.get("IsTruncated"):
                return
            token = page["NextContinuationToken"]


_s3_cache: dict = {}


def get_storage():
    """S3 when AWS_STORAGE_BUCKET is set, else the local filesystem. Read per call so tests can override."""
    bucket = getattr(settings, "AWS_STORAGE_BUCKET", "")
    if bucket:
        if bucket not in _s3_cache:
            _s3_cache[bucket] = S3Storage(bucket)
        return _s3_cache[bucket]
    return LocalStorage()


def upload_url(key, content_type, expires=None) -> str:
    """A link the client can PUT the file to directly (with this Content-Type)."""
    return get_storage().upload_url(key, content_type, _lifetime(expires))


def download_url(key, expires=None) -> str:
    return get_storage().download_url(key, _lifetime(expires))


def put_bytes(key, data: bytes, content_type="application/octet-stream") -> str:
    get_storage().put_bytes(key, data, content_type)
    return key


def read_bytes(key) -> bytes:
    """Raises DomainError file_not_found (404) on either backend when nothing is stored under the key."""
    return get_storage().read_bytes(key)


def read_head(key, limit: int) -> bytes:
    """At most `limit` bytes from the start of the file, without downloading the rest. A customer's upload link
    stays valid for a while, so size it by what was read, never by an earlier HEAD: read `limit + 1` and refuse
    more than `limit`."""
    return get_storage().read_head(key, limit)


def exists(key) -> bool:
    return get_storage().exists(key)


def size(key) -> int:
    """Bytes stored under the key; DomainError file_not_found (404) when there is nothing."""
    return get_storage().size(key)


def delete(key) -> None:
    get_storage().delete(key)


def delete_folder(prefix) -> None:
    """Delete every file under `prefix/` (nothing outside it), on either backend; nothing there is fine."""
    get_storage().delete_folder(prefix)


def delete_after_commit(*keys) -> None:
    """Delete these files once the current transaction commits (a rollback keeps them). Blank keys are skipped."""
    from django.db import transaction

    for key in {k for k in keys if k}:
        transaction.on_commit(lambda key=key: delete(key))
