from datetime import timedelta
from unittest import mock

from django.test import TestCase
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.core.exceptions import DomainError
from apps.core.idempotency import idempotent, purge_expired_keys
from apps.core.models import IdempotencyKey
from apps.core.permissions import ANY
from apps.core.tests.factories import make_user

CALLS = []


class CounterViewSet(viewsets.ViewSet):
    roles_by_action = {"*": ANY}

    @action(detail=True, methods=["post"])
    @idempotent
    def bump(self, request, pk=None):
        if request.data.get("fail"):
            raise DomainError("insufficient_stock", "Only 3 available")
        CALLS.append(request.data.get("qty"))
        return Response({"calls": len(CALLS), "qty": request.data.get("qty"), "price": "149.00"}, status=201)


view = CounterViewSet.as_view({"post": "bump"})


class IdempotencyTests(TestCase):
    def setUp(self):
        CALLS.clear()
        self.factory = APIRequestFactory()
        self.user, self.other = make_user("owner"), make_user("support", "Support")

    def post(self, body, key=None, user=None, pk=1):
        headers = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
        request = self.factory.post(f"/api/v1/things/{pk}/bump/", body, format="json", **headers)
        force_authenticate(request, user=user or self.user)
        response = view(request, pk=pk)
        response.render()
        return response

    def test_repeat_with_same_key_replays_first_response(self):
        first = self.post({"qty": 2}, key="k1")
        again = self.post({"qty": 2}, key="k1")
        self.assertEqual(first.status_code, 201)
        self.assertEqual((again.status_code, again.data), (201, first.data))
        self.assertEqual(again["Idempotent-Replayed"], "true")
        self.assertEqual(CALLS, [2])

    def test_no_header_runs_every_time(self):
        self.post({"qty": 1})
        self.post({"qty": 1})
        self.assertEqual(len(CALLS), 2)
        self.assertFalse(IdempotencyKey.objects.exists())

    def test_same_key_different_request_is_refused(self):
        self.post({"qty": 2}, key="k1")
        for res in (self.post({"qty": 3}, key="k1"), self.post({"qty": 2}, key="k1", pk=2)):
            self.assertEqual(res.status_code, 409)
            self.assertEqual(res.data["error"]["code"], "idempotency_key_reused")
        self.assertEqual(CALLS, [2])

    def test_keys_are_per_user(self):
        self.post({"qty": 2}, key="k1")
        res = self.post({"qty": 2}, key="k1", user=self.other)
        self.assertNotIn("Idempotent-Replayed", res)
        self.assertEqual(len(CALLS), 2)

    def test_error_response_is_not_stored(self):
        res = self.post({"qty": 2, "fail": True}, key="k1")
        self.assertEqual(res.status_code, 409)
        self.assertFalse(IdempotencyKey.objects.exists())
        # the same key can be retried once the problem is gone (a different body is fine then)
        self.assertEqual(self.post({"qty": 2}, key="k1").status_code, 201)
        self.assertEqual(CALLS, [2])

    def test_too_long_key_is_a_validation_error(self):
        res = self.post({"qty": 2}, key="x" * 101)
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data["error"]["code"], "validation_error")
        self.assertEqual(CALLS, [])

    def test_expired_key_runs_again_and_is_purged(self):
        self.post({"qty": 2}, key="k1")
        IdempotencyKey.objects.update(created_at=timezone.now() - timedelta(hours=25))
        res = self.post({"qty": 2}, key="k1")
        self.assertNotIn("Idempotent-Replayed", res)
        self.assertEqual(len(CALLS), 2)
        self.assertEqual(IdempotencyKey.objects.count(), 1)  # the old row was replaced
        self.assertEqual(purge_expired_keys(), 0)
        self.assertEqual(purge_expired_keys(now=timezone.now() + timedelta(hours=25)), 1)

    def test_concurrent_repeat_replays_the_winner(self):
        # Simulate a request that finished between our lookup and our insert.
        from apps.core import idempotency

        real_live = idempotency._live
        first = self.post({"qty": 2}, key="k1")
        with mock.patch.object(idempotency, "_live", side_effect=[None, real_live(self.user, "k1")]):
            res = self.post({"qty": 2}, key="k1")
        self.assertEqual((res.status_code, res.data), (201, first.data))
        self.assertEqual(res["Idempotent-Replayed"], "true")
        # our own run was rolled back with the failed insert, so only one row exists
        self.assertEqual(IdempotencyKey.objects.count(), 1)
