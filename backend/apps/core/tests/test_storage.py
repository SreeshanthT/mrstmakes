import tempfile
import time
from unittest import mock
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
        self.assertEqual(storage.LocalStorage().verify_token(self.token(url)), {"key": key, "action": "get", "content_type": "", "expires": 600})
        storage.delete(key)
        self.assertFalse(storage.exists(key))
        storage.delete(key)  # deleting twice is harmless

    def test_upload_link_carries_content_type(self):
        url = storage.upload_url("stl/DSK-001.stl", "model/stl")
        self.assertEqual(storage.LocalStorage().verify_token(self.token(url))["content_type"], "model/stl")

    def test_tampered_or_expired_token_rejected(self):
        url = storage.download_url("a/b.png", expires=60)
        with self.assertRaises(signing.BadSignature):
            storage.LocalStorage().verify_token(self.token(url) + "x")
        with mock.patch("django.core.signing.time.time", return_value=time.time() + 61):
            with self.assertRaises(signing.SignatureExpired):
                storage.LocalStorage().verify_token(self.token(url))

    def test_custom_expiry_is_honoured(self):
        url = storage.download_url("a/b.png", expires=3600)
        with mock.patch("django.core.signing.time.time", return_value=time.time() + 1800):
            self.assertEqual(storage.LocalStorage().verify_token(self.token(url))["key"], "a/b.png")

    def test_zero_or_negative_expiry_refused(self):
        for expires in (0, -5):
            with self.assertRaises(DomainError) as ctx:
                storage.download_url("a/b.png", expires=expires)
            self.assertEqual(ctx.exception.code, "invalid_expiry")

    def test_missing_file_is_file_not_found(self):
        with self.assertRaises(DomainError) as ctx:
            storage.read_bytes("nope/missing.jpg")
        self.assertEqual((ctx.exception.code, ctx.exception.status_code), ("file_not_found", 404))

    def test_bad_keys_refused(self):
        for key in ("", "../etc/passwd", "a/../../b", "/abs/path", "a" + chr(92) + "b", "a/./b", "a//b", "dir/", "D:evil.txt", "a/D:x", "sp ace"):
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

    def test_read_and_exists(self):
        import io

        from botocore.response import StreamingBody

        backend = storage.get_storage()
        with Stubber(backend.client) as stub:
            stub.add_response("get_object", {"Body": StreamingBody(io.BytesIO(b"%PDF"), 4)}, {"Bucket": "mst-test", "Key": "a/b.pdf"})
            stub.add_response("head_object", {}, {"Bucket": "mst-test", "Key": "a/b.pdf"})
            stub.add_client_error("head_object", service_error_code="404", http_status_code=404)
            stub.add_client_error("get_object", service_error_code="NoSuchKey", http_status_code=404)
            stub.add_client_error("head_object", service_error_code="403", http_status_code=403)
            self.assertEqual(storage.read_bytes("a/b.pdf"), b"%PDF")
            self.assertTrue(storage.exists("a/b.pdf"))
            self.assertFalse(storage.exists("a/c.pdf"))
            with self.assertRaises(DomainError) as ctx:
                storage.read_bytes("a/c.pdf")
            self.assertEqual(ctx.exception.code, "file_not_found")
            from botocore.exceptions import ClientError

            with self.assertRaises(ClientError):  # access denied is not "missing"
                storage.exists("a/d.pdf")

    def test_bad_key_refused_before_any_call(self):
        with self.assertRaises(DomainError):
            storage.upload_url("../x", "image/png")


class LocalFileViewTests(SimpleTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        override = override_settings(AWS_STORAGE_BUCKET="", MEDIA_ROOT=self.tmp.name, MEDIA_URL="/media/")
        override.enable()
        self.addCleanup(override.disable)

    def test_upload_then_download_through_links(self):
        up = storage.upload_url("lithophane/7/photo.jpg", "image/jpeg")
        res = self.client.put(up, data=b"JPEGDATA", content_type="image/jpeg")
        self.assertEqual(res.status_code, 200)
        res = self.client.get(storage.download_url("lithophane/7/photo.jpg"))
        self.assertEqual((res.status_code, res.content), (200, b"JPEGDATA"))

    def test_link_misuse_refused(self):
        storage.put_bytes("a/b.png", b"x")
        down = storage.download_url("a/b.png")
        up = storage.upload_url("a/b.png", "image/png")
        cases = [
            (self.client.get("/media/a/b.png"), "bad_link"),  # no token
            (self.client.get(down.replace("a/b.png", "a/c.png")), "bad_link"),  # other key
            (self.client.put(down, data=b"y", content_type="image/png"), "bad_link"),  # GET link used to PUT
            (self.client.put(up, data=b"y", content_type="text/html"), "bad_link"),  # other content type
        ]
        for res, code in cases:
            self.assertEqual((res.status_code, res.json()["error"]["code"]), (403, code))
        self.assertEqual(storage.read_bytes("a/b.png"), b"x")
        with mock.patch("django.core.signing.time.time", return_value=time.time() + 601):
            res = self.client.get(down)
        self.assertEqual(res.json()["error"]["code"], "link_expired")

    def test_photo_over_django_form_limit_is_stored(self):
        # 5 MB is above DATA_UPLOAD_MAX_MEMORY_SIZE (2.5 MB) but within the upload links' own limit
        data = b"\xff\xd8" + b"x" * (5 * 1024 * 1024)
        res = self.client.put(storage.upload_url("store/q/photo.jpg", "image/jpeg"), data=data,
                              content_type="image/jpeg")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(storage.read_bytes("store/q/photo.jpg"), data)

    def test_upload_limit_boundary(self):
        from apps.core import file_views

        up = storage.upload_url("a/big.jpg", "image/jpeg")
        with mock.patch.object(file_views, "MAX_UPLOAD_BYTES", 1000):
            too_big = self.client.put(up, data=b"x" * 1001, content_type="image/jpeg")
            self.assertFalse(storage.exists("a/big.jpg"))
            exact = self.client.put(up, data=b"x" * 1000, content_type="image/jpeg")
        self.assertEqual((too_big.status_code, too_big.json()["error"]["code"]), (413, "file_too_large"))
        self.assertEqual(exact.status_code, 200)

    def test_declared_length_over_the_limit_is_refused_before_reading(self):
        from apps.core import file_views

        up = storage.upload_url("a/huge.jpg", "image/jpeg")
        with mock.patch.object(file_views, "MAX_UPLOAD_BYTES", 1000), \
                mock.patch("django.core.handlers.wsgi.WSGIRequest.read", side_effect=AssertionError("read")):
            res = self.client.generic("PUT", up, data=b"x" * 10, content_type="image/jpeg",
                                      CONTENT_LENGTH="5000")
        self.assertEqual((res.status_code, res.json()["error"]["code"]), (413, "file_too_large"))
        self.assertFalse(storage.exists("a/huge.jpg"))

    def test_upload_without_length_is_refused_not_stored_empty(self):
        up = storage.upload_url("a/chunked.jpg", "image/jpeg")
        # the test client drops Content-Type with an empty body, so set it as a chunked client would send it
        res = self.client.generic("PUT", up, data=b"", CONTENT_TYPE="image/jpeg")
        self.assertEqual((res.status_code, res.json()["error"]["code"]), (411, "length_required"))
        self.assertFalse(storage.exists("a/chunked.jpg"))

    def test_missing_file_is_404(self):
        res = self.client.get(storage.download_url("a/none.png"))
        self.assertEqual((res.status_code, res.json()["error"]["code"]), (404, "file_not_found"))
