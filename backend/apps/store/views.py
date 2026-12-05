"""Public store endpoints (docs/06 "Public store API"): no login, throttled, Turnstile on the costly ones."""
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.core.permissions import PublicStorePermission

from . import services
from .serializers import (
    DesignQuoteCreateSerializer, EstimateRequestSerializer, EstimateSerializer, LithophaneOptionsSerializer,
    QuoteCreatedSerializer, QuoteCreateSerializer, QuoteSerializer, StoreCheckoutSerializer, StoreDesignSerializer,
    StoreOrderCreateSerializer, StoreOrderStatusSerializer,
)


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


class PaymentOptionsView(PublicStoreView):
    """GET /store/payment/: how orders are paid now (offline or razorpay) and the contact links (docs/06)."""

    def get(self, request):
        from apps.core.services import store_payment_options

        return Response(store_payment_options())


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


class QuoteCreateView(PublicStoreView):
    """POST /store/lithophane/quotes/: a quote with its estimate and links to upload the photo (docs/06)."""

    throttle_scope = "store_quote"

    def post(self, request):
        if isinstance(request.data, dict) and "design" in request.data:
            return self._design_quote(request)
        data = QuoteCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        services.verify_turnstile(v["turnstile_token"], client_ip(request))  # before any work is done
        quote, photo_url, preview_url = services.create_quote(
            size_id=v["size"], params=v["params"], volume_mm3=v["volume_mm3"], detail_mm=v["detail_mm"],
            photo_content_type=v["photo_content_type"], preview_content_type=v["preview_content_type"])
        return Response(QuoteCreatedSerializer({
            "token": quote.token, "photo_upload_url": photo_url, "preview_upload_url": preview_url,
            "est_price": quote.est_price, "expires_at": quote.expires_at}).data, status=201)


    def _design_quote(self, request):
        """A ready-made design at one size: ready at once, no upload and no slicing (docs/06)."""
        data = DesignQuoteCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        services.verify_turnstile(v["turnstile_token"], client_ip(request))
        quote = services.create_design_quote(design_id=v["design"], size_id=v["size"])
        return Response(QuoteSerializer(services.quote_view(quote)).data, status=201)


class StoreDesignsView(PublicStoreView):
    """GET /store/designs/: the ready-made designs on sale, with a price per size (docs/06)."""

    def get(self, request):
        if request.query_params.get("kind") == "honeycomb":
            from apps.honeycomb import services as honeycomb

            return Response(honeycomb.store_designs())
        return Response(StoreDesignSerializer(services.store_designs(), many=True).data)


class QuoteSubmitView(PublicStoreView):
    """POST /store/lithophane/quotes/<token>/submit/: the photo is uploaded; start the exact slice."""

    throttle_scope = "store_quote_submit"  # the token is unguessable; creating a quote is the costly part

    def post(self, request, token):
        quote = services.submit_quote(token)
        return Response({"token": quote.token, "status": quote.status}, status=202)


class QuoteUploadLinksView(PublicStoreView):
    """POST /store/lithophane/quotes/<token>/upload-links/: fresh upload links while the quote waits."""

    throttle_scope = "store_quote_submit"

    def post(self, request, token):
        return Response(services.new_upload_links(token))


class QuoteView(PublicStoreView):
    """GET /store/lithophane/quotes/<token>/: the quote's state and price, as a customer may see it."""

    def get(self, request, token):
        return Response(QuoteSerializer(services.read_quote(token)).data)


class QuoteAcceptView(PublicStoreView):
    """POST /store/lithophane/quotes/<token>/accept/: the customer accepts the final price."""

    throttle_scope = "store_quote_submit"

    def post(self, request, token):
        return Response(QuoteSerializer(services.accept_quote(token)).data)


class StoreOrderCreateView(PublicStoreView):
    """POST /store/orders/: a website order from a ready quote, with its Razorpay order (docs/06)."""

    throttle_scope = "store_order"

    def post(self, request):
        data = StoreOrderCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        services.verify_turnstile(v["turnstile_token"], client_ip(request))  # before any work is done
        checkout, created = services.place_store_order(
            quote_token=v["quote"], name=v["name"], phone=v["phone"], email=v["email"], address=v["address"])
        return Response(StoreCheckoutSerializer(checkout).data, status=201 if created else 200)


class StoreOrderView(PublicStoreView):
    """GET /store/orders/<public_token>/: what the thank-you page shows (docs/06)."""

    def get(self, request, token):
        return Response(StoreOrderStatusSerializer(services.store_order_status(token)).data)
