import tempfile
import time
from urllib.parse import parse_qs, urlparse

from botocore.stub import Stubber
from django.core import signing
from django.test import SimpleTestCase, override_settings

from apps.core import storage
from apps.core.exceptions import DomainError


class LocalStorageTests(SimpleTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        override = override_settings(AWS_STORAGE_BUCKET="", MEDIA_ROOT=self.tmp.name, MEDIA_URL="/media/")
        override.enable()
        self.addCleanup(override.disable)

    def token(self, url):
        return parse_qs(urlparse(url).query)["token"][0]

    def test_round_trip_put_download_delete(self):
        self.assertIsInstance(storage.get_storage(), storage.LocalStorage)
        key = storage.put_bytes("lithophane/42/photo.jpg", b"\xff\xd8jpeg", "image/jpeg")
        self.assertTrue(storage.exists(key))
        self.assertEqual(storage.read_bytes(key), b"\xff\xd8jpeg")
        url = storage.download_url(key)
        self.assertTrue(url.startswith("/media/lithophane/42/photo.jpg?token="))
        self.assertEqual(storage.LocalStorage().verify_token(self.token(url)), {"key": key, "action": "get", "content_type": ""})
        storage.delete(key)
        self.assertFalse(storage.exists(key))
        storage.delete(key)  # deleting twice is harmless

    def test_upload_link_carries_content_type(self):
        url = storage.upload_url("stl/DSK-001.stl", "model/stl")
        self.assertEqual(storage.LocalStorage().verify_token(self.token(url))["content_type"], "model/stl")

    def test_tampered_or_expired_token_rejected(self):
        url = storage.download_url("a/b.png")
        with self.assertRaises(signing.BadSignature):
            storage.LocalStorage().verify_token(self.token(url) + "x")
        old = signing.TimestampSigner(salt=storage.LocalStorage.salt)
        real_time = time.time
        try:
            time.time = lambda: real_time() - 3600
            stale = old.sign_object({"key": "a/b.png", "action": "get", "content_type": ""})
        finally:
            time.time = real_time
        with self.assertRaises(signing.SignatureExpired):
            storage.LocalStorage().verify_token(stale)

    def test_bad_keys_refused(self):
        for key in ("", "../etc/passwd", "a/../../b", "/abs/path", "a" + chr(92) + "b", "a/./b", "a//b", "dir/"):
            with self.assertRaises(DomainError, msg=key) as ctx:
                storage.put_bytes(key, b"x")
            self.assertEqual(ctx.exception.code, "invalid_key")


@override_settings(
    AWS_STORAGE_BUCKET="mst-test", AWS_REGION="ap-south-1", AWS_ACCESS_KEY_ID="AKIATEST",
    AWS_SECRET_ACCESS_KEY="secret", AWS_S3_ENDPOINT_URL="",
)
class S3StorageTests(SimpleTestCase):
    def setUp(self):
        storage._s3_cache.clear()
        self.addCleanup(storage._s3_cache.clear)

    def test_backend_chosen_by_bucket_setting(self):
        self.assertIsInstance(storage.get_storage(), storage.S3Storage)

    def test_presigned_upload_url_has_expiry_and_content_type(self):
        url = urlparse(storage.upload_url("lithophane/42/photo.jpg", "image/jpeg", expires=300))
        query = parse_qs(url.query)
        self.assertIn("mst-test", url.netloc + url.path)
        self.assertTrue(url.path.endswith("/lithophane/42/photo.jpg"))
        self.assertEqual(query["X-Amz-Expires"], ["300"])
        self.assertIn("content-type", query["X-Amz-SignedHeaders"][0])

    def test_presigned_download_url_uses_default_lifetime(self):
        query = parse_qs(urlparse(storage.download_url("labels/MST-10001.pdf")).query)
        self.assertEqual(query["X-Amz-Expires"], ["600"])

    def test_put_read_delete_call_s3(self):
        backend = storage.get_storage()
        with Stubber(backend.client) as stub:
            stub.add_response(
                "put_object", {}, {"Bucket": "mst-test", "Key": "a/b.pdf", "Body": b"%PDF", "ContentType": "application/pdf"}
            )
            stub.add_response("delete_object", {}, {"Bucket": "mst-test", "Key": "a/b.pdf"})
            storage.put_bytes("a/b.pdf", b"%PDF", "application/pdf")
            storage.delete("a/b.pdf")
            stub.assert_no_pending_responses()

    def test_bad_key_refused_before_any_call(self):
        with self.assertRaises(DomainError):
            storage.upload_url("../x", "image/png")
