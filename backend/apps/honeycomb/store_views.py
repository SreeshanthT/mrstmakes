"""Public honeycomb store endpoints (docs/06 "/store/honeycomb/"): no login, throttled, Turnstile on create."""
from rest_framework import serializers
from rest_framework.response import Response

from apps.store import services as store
from apps.store.views import PublicStoreView, client_ip

from . import engine, services


class QuoteCreateSerializer(serializers.Serializer):
    photo_content_type = serializers.ChoiceField(choices=list(services.UPLOAD_TYPES))
    consent = serializers.BooleanField()
    turnstile_token = serializers.CharField(max_length=2048, allow_blank=True)

    def validate_consent(self, value):
        if not value:
            raise serializers.ValidationError("We need your consent to use the photo for this order.")
        return value


class DesignQuoteSerializer(serializers.Serializer):
    design = serializers.IntegerField(min_value=1)
    frame = serializers.IntegerField(min_value=1)
    turnstile_token = serializers.CharField(max_length=2048, allow_blank=True)


class StyleFiguresMixin(serializers.Serializer):
    """Honeycomb and black & white send their cell stats (lattice_mm2, wall_mm); line art (#309) the strokes' area
    (black_mm2). Without a style the frame's product decides (#327), and the service says what is missing."""

    lattice_mm2 = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=0, required=False)
    wall_mm = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=0, required=False)
    black_mm2 = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=0, required=False)

    def style_of(self, attrs) -> str | None:
        return attrs.get("style")

    def validate(self, attrs):
        style = self.style_of(attrs)
        if style is None:
            return attrs
        needed = ("black_mm2",) if style == "line" else ("lattice_mm2", "wall_mm")
        missing = {k: ["This field is required."] for k in needed if attrs.get(k) is None}
        if missing:
            raise serializers.ValidationError(missing)
        return attrs


class EstimateRequestSerializer(StyleFiguresMixin):
    frame = serializers.IntegerField(min_value=1)
    orient = serializers.ChoiceField(choices=["portrait", "landscape"])
    # the frame's product (#327); sent, it must match
    style = serializers.ChoiceField(choices=["honeycomb", "duo", "line"], required=False)
    mesh = serializers.FloatField(required=False)  # line art: the mesh size (cleaned like the settings)


class EstimateView(PublicStoreView):
    """POST /store/honeycomb/estimate/: the instant price from the browser's cell stats (docs/06)."""

    throttle_scope = "store_estimate"

    def post(self, request):
        data = EstimateRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        answer = services.estimate_price(frame_id=v["frame"], orient=v["orient"], lattice_mm2=v.get("lattice_mm2"),
                                         wall_mm=v.get("wall_mm"), style=v.get("style"), black_mm2=v.get("black_mm2"),
                                         mesh=v.get("mesh"))
        return Response({"price": str(answer["price"]), "eta_days": answer["eta_days"],
                         "currency": answer["currency"]})


class PriceRequestSerializer(StyleFiguresMixin):
    frame = serializers.IntegerField(min_value=1)
    settings = serializers.DictField(required=False, default=dict)

    def style_of(self, attrs) -> str | None:
        style = (attrs.get("settings") or {}).get("style")
        return style if style in engine.STYLES else None


class QuotePriceView(PublicStoreView):
    """POST /store/honeycomb/quotes/<token>/price/: the final price of the piece as set up (built and sliced)."""

    throttle_scope = "store_quote_submit"

    def post(self, request, token):
        data = PriceRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        quote, preview_url = services.request_price(token, frame_id=v["frame"], settings=v["settings"],
                                                    lattice_mm2=v.get("lattice_mm2"), wall_mm=v.get("wall_mm"),
                                                    black_mm2=v.get("black_mm2"))
        return Response({**services.read_quote(quote.token), "preview_upload_url": preview_url}, status=202)


class QuoteAcceptView(PublicStoreView):
    """POST /store/honeycomb/quotes/<token>/accept/: the customer accepts the final price."""

    throttle_scope = "store_quote_submit"

    def post(self, request, token):
        return Response(services.accept_price(token))


class OptionsView(PublicStoreView):
    """GET /store/honeycomb/options/?style=: one honeycomb product's frames (#327; default the desk-stand
    honeycomb) and the engine numbers for the live preview."""

    def get(self, request):
        return Response(services.store_options(request.query_params.get("style") or "honeycomb"))


class QuoteCreateView(PublicStoreView):
    """POST /store/honeycomb/quotes/: a quote and a link to upload the photo to."""

    throttle_scope = "store_quote"

    def post(self, request):
        if isinstance(request.data, dict) and "design" in request.data:
            return self._design_quote(request)
        data = QuoteCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        store.verify_turnstile(v["turnstile_token"], client_ip(request))  # before any work is done
        quote, photo_url = services.create_quote(photo_content_type=v["photo_content_type"])
        return Response({"token": quote.token, "photo_upload_url": photo_url, "expires_at": quote.expires_at},
                        status=201)

    def _design_quote(self, request):
        """A ready-made design in one frame: priced and accepted at once, no photo (docs/06; #298)."""
        data = DesignQuoteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        store.verify_turnstile(v["turnstile_token"], client_ip(request))
        quote = services.create_design_quote(design_id=v["design"], frame_id=v["frame"])
        return Response(services.read_quote(quote.token), status=201)


class QuoteView(PublicStoreView):
    """GET /store/honeycomb/quotes/<token>/: the state, and a short link to the prepared image when ready."""

    def get(self, request, token):
        return Response(services.read_quote(token))


class QuoteSubmitView(PublicStoreView):
    """POST /store/honeycomb/quotes/<token>/submit/: the photo is uploaded; prepare it."""

    throttle_scope = "store_quote_submit"

    def post(self, request, token):
        quote = services.submit_quote(token)
        return Response({"token": quote.token, "status": quote.status}, status=202)


class QuoteUploadLinkView(PublicStoreView):
    """POST /store/honeycomb/quotes/<token>/upload-links/: a fresh upload link while the quote waits."""

    throttle_scope = "store_quote_submit"

    def post(self, request, token):
        return Response(services.new_upload_link(token))
