from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.core.exceptions import DomainError
from apps.core.idempotency import idempotent, purge_expired_keys
from apps.core.models import IdempotencyKey
from apps.core.permissions import SIGNED_IN
from apps.core.tests.factories import make_user

CALLS = []


class CounterViewSet(viewsets.ViewSet):
    perms_by_action = {"*": SIGNED_IN}

    @action(detail=True, methods=["post"])
    @idempotent
    def bump(self, request, pk=None):
        if request.data.get("fail"):
            raise DomainError("insufficient_stock", "Only 3 available")
        CALLS.append(request.data.get("qty"))
        return Response({"calls": len(CALLS), "qty": request.data.get("qty"), "price": "149.00"}, status=201)

    @action(detail=True, methods=["post"])
    @idempotent
    def empty(self, request, pk=None):
        CALLS.append("empty")
        return Response(status=204, headers={"Location": f"/api/v1/things/{pk}/"})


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

    def test_retry_while_first_call_runs_is_refused_not_rerun(self):
        # The first call has claimed the key but not finished (e.g. waiting on the carrier).
        IdempotencyKey.objects.create(
            user=self.user, key="k1", method="POST", path="/api/v1/things/1/bump/",
            request_hash=self.hash_of({"qty": 2}),
        )
        res = self.post({"qty": 2}, key="k1")
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.data["error"]["code"], "idempotency_key_in_progress")
        self.assertEqual(CALLS, [])

    def test_abandoned_claim_can_be_taken_over(self):
        IdempotencyKey.objects.create(
            user=self.user, key="k1", method="POST", path="/api/v1/things/1/bump/",
            request_hash=self.hash_of({"qty": 2}),
        )
        IdempotencyKey.objects.update(created_at=timezone.now() - timedelta(minutes=6))
        self.assertEqual(self.post({"qty": 2}, key="k1").status_code, 201)
        self.assertEqual(CALLS, [2])

    def test_db_work_of_failed_action_rolls_back_and_claim_is_released(self):
        res = self.post({"qty": 2, "fail": True}, key="k1")
        self.assertEqual(res.status_code, 409)
        self.assertFalse(IdempotencyKey.objects.exists())

    def test_empty_body_and_location_are_replayed(self):
        empty_view = CounterViewSet.as_view({"post": "empty"})

        def call():
            request = self.factory.post("/api/v1/things/1/empty/", {}, format="json", HTTP_IDEMPOTENCY_KEY="e1")
            force_authenticate(request, user=self.user)
            return empty_view(request, pk=1)

        first, again = call(), call()
        self.assertEqual((first.status_code, again.status_code), (204, 204))
        self.assertIsNone(again.data)
        self.assertEqual(again["Location"], "/api/v1/things/1/")
        self.assertEqual(again["Idempotent-Replayed"], "true")
        self.assertEqual(len(CALLS), 1)

    def test_query_param_order_does_not_matter(self):
        def call(query):
            request = self.factory.post(
                f"/api/v1/things/1/bump/{query}", {"qty": 2}, format="json", HTTP_IDEMPOTENCY_KEY="q1"
            )
            force_authenticate(request, user=self.user)
            return view(request, pk=1)

        call("?a=1&b=2")
        self.assertEqual(call("?b=2&a=1").status_code, 201)
        self.assertEqual(CALLS, [2])

    def hash_of(self, body):
        from rest_framework.request import Request
        from rest_framework.parsers import JSONParser

        from apps.core.idempotency import request_hash

        raw = self.factory.post("/api/v1/things/1/bump/", body, format="json")
        return request_hash(Request(raw, parsers=[JSONParser()]))
