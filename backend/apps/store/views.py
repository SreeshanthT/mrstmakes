"""Public store endpoints (docs/06 "Public store API"): no login, throttled, Turnstile on the costly ones."""
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.core.permissions import PublicStorePermission

from . import services
from .serializers import EstimateRequestSerializer, EstimateSerializer, LithophaneOptionsSerializer


def client_ip(request) -> str | None:
    """The caller's address by the same rule as the throttle: REMOTE_ADDR, or the address the trusted
    proxies (TRUSTED_PROXY_COUNT) appended to X-Forwarded-For; never a client-chosen header."""
    return ScopedRateThrottle().get_ident(request)


class PublicStoreView(APIView):
    """Base for every store view: anonymous, rate-limited per IP by `throttle_scope`."""

    public_store = True
    authentication_classes = []
    permission_classes = [PublicStorePermission]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "store_read"


class HealthView(PublicStoreView):
    """GET /store/health/: the store frontend checks that the API answers."""

    def get(self, request):
        return Response({"status": "ok"})


class LithophaneOptionsView(PublicStoreView):
    """GET /store/lithophane/options/: the sizes the store offers, with a "from" price each (docs/06)."""

    def get(self, request):
        return Response(LithophaneOptionsSerializer(services.lithophane_options()).data)


class LithophaneEstimateView(PublicStoreView):
    """POST /store/lithophane/estimate/: the instant price from the browser's preview stats (docs/06)."""

    throttle_scope = "store_estimate"

    def post(self, request):
        data = EstimateRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        answer = services.estimate_price(size_id=data.validated_data["size"],
                                         volume_mm3=data.validated_data["volume_mm3"],
                                         detail_mm=data.validated_data["detail_mm"])
        return Response(EstimateSerializer(answer).data)
