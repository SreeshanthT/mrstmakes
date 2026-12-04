"""storage.delete_folder (#247): everything under a prefix, nothing outside it, on the local backend and S3."""
import tempfile
from unittest import mock

from django.test import SimpleTestCase, override_settings

from apps.core import storage


class DeleteFolderTests(SimpleTestCase):
    def test_local_deletes_the_folder_only(self):
        with tempfile.TemporaryDirectory() as tmp, override_settings(MEDIA_ROOT=tmp, AWS_STORAGE_BUCKET=""):
            for key in ("a/b/one.png", "a/b/c/two.png", "a/bc/keep.png", "a/keep.png"):
                storage.put_bytes(key, b"x")
            storage.delete_folder("a/b")
            self.assertEqual([k for k in ("a/b/one.png", "a/b/c/two.png", "a/bc/keep.png", "a/keep.png")
                              if storage.exists(k)], ["a/bc/keep.png", "a/keep.png"])
            storage.delete_folder("a/b")  # nothing there is fine

    def test_s3_lists_by_prefix_and_deletes_every_page(self):
        client = mock.Mock()
        client.list_objects_v2.side_effect = [
            {"Contents": [{"Key": "a/b/1"}], "IsTruncated": True, "NextContinuationToken": "t"},
            {"Contents": [{"Key": "a/b/2"}], "IsTruncated": False},
        ]
        storage.S3Storage(bucket="bkt", client=client).delete_folder("a/b")
        self.assertEqual(client.list_objects_v2.call_args_list[0].kwargs["Prefix"], "a/b/")  # not a/bc
        self.assertEqual(client.list_objects_v2.call_args_list[1].kwargs["ContinuationToken"], "t")
        self.assertEqual([c.kwargs["Delete"]["Objects"] for c in client.delete_objects.call_args_list],
                         [[{"Key": "a/b/1"}], [{"Key": "a/b/2"}]])

    def test_a_bad_prefix_is_refused(self):
        with self.assertRaises(Exception):
            storage.S3Storage(bucket="bkt", client=mock.Mock()).delete_folder("../x")
