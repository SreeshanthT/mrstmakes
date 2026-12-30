"""Public store endpoints (docs/06 "Public store API"): no staff login, throttled per IP, Turnstile on the costly ones;
ordering and the account pages need a customer account (#337)."""
from rest_framework.decorators import action
from rest_framework.parsers import JSONParser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.core.permissions import PublicStorePermission, crud_perms
from apps.core.viewsets import NoDeleteViewSet

from . import accounts, services
from .accounts import SignedInAccount, StoreAccountAuthentication
from .models import StoreAccount
from .serializers import (
    AccountOrderSerializer, AccountSerializer, AddressBookSerializer, CartAddSerializer, CartCheckoutSerializer,
    CartMergeSerializer, CartQtySerializer, CodeRequestSerializer, CodeVerifySerializer, LoginSerializer,
    PasswordSerializer, WishlistAddSerializer, stored_address,
)
from .serializers import (
    DesignQuoteCreateSerializer, EstimateRequestSerializer, EstimateSerializer, LithophaneOptionsSerializer,
    QuoteCreatedSerializer, QuoteCreateSerializer, QuoteSerializer, StoreCheckoutSerializer, StoreDesignSerializer,
    StoreOrderCreateSerializer, StoreOrderStatusSerializer, StoreShowcaseSerializer,
)


def client_ip(request) -> str | None:
    """The caller's address by the same rule as the throttle: REMOTE_ADDR, or the address the trusted
    proxies (TRUSTED_PROXY_COUNT) appended to X-Forwarded-For; never a client-chosen header."""
    return ScopedRateThrottle().get_ident(request)


class StoreIPThrottle(ScopedRateThrottle):
    """Per IP by scope, also for a signed-in customer (#337): DRF's own keys an authenticated user by id, so fresh
    accounts would each get their own allowance."""

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class PublicStoreView(APIView):
    """Base for every store view: rate-limited per IP by `throttle_scope`. No staff token is ever read; the account
    and order views read only the customer's account cookie (#337)."""

    public_store = True
    authentication_classes = []
    permission_classes = [PublicStorePermission]
    throttle_classes = [StoreIPThrottle]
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


class PhotoProductsView(PublicStoreView):
    """GET /store/photo-products/: what the store makes from a customer's photo now, in store order (docs/06; #385)."""

    def get(self, request):
        from apps.core.services import photo_products_on_sale

        return Response({"on_sale": photo_products_on_sale()})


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

            return Response(honeycomb.store_designs(style=request.query_params.get("style") or None))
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
    """POST /store/orders/: a website order from a ready quote, with its Razorpay order (docs/06). Signed in only
    (#337): the order is the account's, its email the account's."""

    throttle_scope = "store_order"
    authentication_classes = [StoreAccountAuthentication]
    permission_classes = [SignedInAccount]
    parser_classes = [JSONParser]

    def post(self, request):
        data = StoreOrderCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        services.verify_turnstile(v["turnstile_token"], client_ip(request))  # before any work is done
        checkout, created = services.place_store_order(
            quote_token=v["quote"], name=v["name"], phone=v["phone"], email=request.user.email,
            address=v["address"], account=request.user)
        return Response(StoreCheckoutSerializer(checkout).data, status=201 if created else 200)


class StoreOrderView(PublicStoreView):
    """GET /store/orders/<public_token>/: what the thank-you page shows (docs/06)."""

    def get(self, request, token):
        return Response(StoreOrderStatusSerializer(services.store_order_status(token)).data)


class StoreHomeView(PublicStoreView):
    """GET /store/home/: the home page's Trending designs (both kinds) and workshop cards (docs/06; #300)."""

    def get(self, request):
        return Response(services.store_home())


SHOWCASE_PERMS = crud_perms("store", "storeshowcase")


class StoreShowcaseViewSet(NoDeleteViewSet):
    """/store-showcase/: the home page's workshop cards, for staff (docs/06; #300). Made inactive, never deleted."""

    serializer_class = StoreShowcaseSerializer
    perms_by_action = {**SHOWCASE_PERMS, "image": SHOWCASE_PERMS["partial_update"],
                       "confirm_image": SHOWCASE_PERMS["partial_update"]}

    def get_queryset(self):
        return services.showcase_queryset()

    def create(self, request, *args, **kwargs):
        data = self.get_serializer(data=request.data)
        data.is_valid(raise_exception=True)
        item = services.create_showcase(actor=request.user, **data.validated_data)
        return Response(self.get_serializer(item).data, status=201)

    def update(self, request, *args, **kwargs):
        item = self.get_object()
        data = self.get_serializer(item, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        item = services.update_showcase(actor=request.user, item_id=item.pk, **data.validated_data)
        return Response(self.get_serializer(item).data)

    @action(detail=True, methods=["post"])
    def image(self, request, pk=None):
        """New picture, step 1: a signed link to PUT the file to."""
        item, upload_url = services.start_showcase_image(actor=request.user, item_id=self.get_object().pk,
                                                         content_type=str(request.data.get("content_type", "")))
        return Response({**self.get_serializer(item).data, "upload_url": upload_url})

    @action(detail=True, methods=["post"], url_path="image/confirm")
    def confirm_image(self, request, pk=None):
        """Step 2: the uploaded file becomes the picture."""
        item = services.confirm_showcase_image(actor=request.user, item_id=self.get_object().pk)
        return Response(self.get_serializer(item).data)


# ---- customer accounts (docs/06 "/store/account/"; #337) -----------------------------------------------------

class AccountView(PublicStoreView):
    """Base for the account endpoints: the account cookie only (never a staff token), JSON only, so a form posted
    from another site is refused before anything happens."""

    authentication_classes = [StoreAccountAuthentication]
    permission_classes = [SignedInAccount]
    parser_classes = [JSONParser]
    throttle_scope = "store_account"


class SignInView(AccountView):
    """The sign-in steps: open to anyone."""

    permission_classes = [PublicStorePermission]
    throttle_scope = "store_account_login"


class AccountCodeView(SignInView):
    """POST /store/account/code/: email a sign-in code. Always 200 (never says whether an account exists)."""

    throttle_scope = "store_account_code"

    def post(self, request):
        data = CodeRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.verify_turnstile(data.validated_data["turnstile_token"], client_ip(request))
        accounts.send_code(data.validated_data["email"])
        return Response({"sent": True})


class AccountVerifyView(SignInView):
    """POST /store/account/verify/: sign in with the emailed code (a first sign-in makes the account)."""

    def post(self, request):
        data = CodeVerifySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        account = accounts.verify_code(data.validated_data["email"], data.validated_data["code"])
        response = Response({"account": AccountSerializer(account).data})
        accounts.start_session(response, account, "code")
        return response


class AccountLoginView(SignInView):
    """POST /store/account/login/: sign in with email and password."""

    def post(self, request):
        data = LoginSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        account = accounts.login(data.validated_data["email"], data.validated_data["password"])
        response = Response({"account": AccountSerializer(account).data})
        accounts.start_session(response, account, "password")
        return response


class AccountLogoutView(SignInView):
    """POST /store/account/logout/: this browser signs out (signed out already: the same answer)."""

    throttle_scope = "store_account"  # never blocked by the sign-in limit

    def post(self, request):
        response = Response({"account": None})
        accounts.end_session(request, response)
        return response


class AccountMeView(AccountView):
    """GET /store/account/: who is signed in ({"account": null} when nobody). PATCH: name and phone."""

    permission_classes = [PublicStorePermission]
    throttle_scope = "store_read"

    def get(self, request):
        signed_in = isinstance(request.user, StoreAccount)
        return Response({"account": AccountSerializer(request.user).data if signed_in else None})

    def patch(self, request):
        SignedInAccount().has_permission(request, self)
        data = AccountSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        account = accounts.update_profile(request.user, **data.validated_data)
        return Response({"account": AccountSerializer(account).data})


class AccountPasswordView(AccountView):
    """POST /store/account/password/: set or change the password (the other sessions end)."""

    throttle_scope = "store_account_login"

    def post(self, request):
        data = PasswordSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        accounts.set_password(request.user, request.auth, **data.validated_data)
        return Response({"account": AccountSerializer(request.user).data})


class AccountAddressesView(AccountView):
    """GET /store/account/addresses/: the address book. POST: add one."""

    def get(self, request):
        return Response([stored_address(a) for a in request.user.addresses.all()])

    def post(self, request):
        data = AddressBookSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        address = accounts.save_address(request.user, _address_values(data.validated_data),
                                        make_default=data.validated_data.get("is_default"))
        return Response(stored_address(address), status=201)


class AccountAddressView(AccountView):
    """PATCH /store/account/addresses/<id>/: change it (or make it the default). DELETE: remove it."""

    def patch(self, request, pk):
        data = AddressBookSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        address = accounts.save_address(request.user, _address_values(data.validated_data), address_id=pk,
                                        make_default=data.validated_data.get("is_default"))
        return Response(stored_address(address))

    def delete(self, request, pk):
        accounts.remove_address(request.user, pk)
        return Response(status=204)


class AccountOrdersView(AccountView):
    """GET /store/account/orders/: the account's own orders, newest first."""

    def get(self, request):
        return Response(AccountOrderSerializer(accounts.account_orders(request.user), many=True).data)


def _address_values(v: dict) -> dict:
    out = {k: v[k] for k in ("name", "phone") if k in v}
    if "address" in v:
        a = v["address"]
        out.update(line1=a["line1"], line2=a.get("line2", ""), city=a["city"], state=a["state"],
                   pincode=a["pincode"])
    return out


# ---- the shop (docs/06 "/store/shop/"; #338) -----------------------------------------------------------------

class ShopView(PublicStoreView):
    """GET /store/shop/?category=: the listed products and the categories that have one. No costs."""

    def get(self, request):
        from apps.catalog import shop

        category = request.query_params.get("category") or None
        return Response({"categories": shop.shop_categories(), "products": shop.shop_rows(category)})


class ShopProductView(PublicStoreView):
    """GET /store/shop/<sku>/: one listed product (404 when it is not)."""

    def get(self, request, sku):
        from apps.catalog import shop

        return Response(shop.shop_product(sku))


# ---- cart and wishlist (docs/06 "/store/cart/"; #339) ---------------------------------------------------------

class CartView(AccountView):
    """GET /store/cart/: every line priced and checked now. POST: add a product ({product: sku, qty}) or a
    quote ({quote: token})."""

    def get(self, request):
        from . import cart

        return Response(cart.read_cart(request.user))

    def post(self, request):
        from . import cart

        data = CartAddSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        cart.add_line(request.user, product=v.get("product"), qty=v["qty"],
                      quote=v.get("quote"))
        return Response(cart.read_cart(request.user), status=201)


class CartLineView(AccountView):
    """PATCH /store/cart/<id>/ {qty}; DELETE removes the line."""

    def patch(self, request, pk):
        from . import cart

        data = CartQtySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        cart.set_qty(request.user, pk, data.validated_data["qty"])
        return Response(cart.read_cart(request.user))

    def delete(self, request, pk):
        from . import cart

        cart.remove_line(request.user, pk)
        return Response(cart.read_cart(request.user))


class CartMergeView(AccountView):
    """POST /store/cart/merge/ {lines}: the browser's cart at sign-in."""

    def post(self, request):
        from . import cart

        data = CartMergeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        cart.merge(request.user, data.validated_data["lines"])
        return Response(cart.read_cart(request.user))


class CartCheckoutView(AccountView):
    """POST /store/cart/checkout/: one order for the whole cart, with its Razorpay order (or offline)."""

    throttle_scope = "store_order"

    def post(self, request):
        from . import cart

        data = CartCheckoutSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        services.verify_turnstile(v["turnstile_token"], client_ip(request))
        checkout = cart.checkout(account=request.user, name=v["name"], phone=v["phone"], address=v["address"],
                                 expected_total=v["total"])
        return Response(StoreCheckoutSerializer(checkout).data, status=201)


class AccountOrderPayView(AccountView):
    """POST /store/account/orders/<public_token>/pay/: open the payment again for one's own unpaid order."""

    throttle_scope = "store_order"

    def post(self, request, token):
        from . import cart

        return Response(StoreCheckoutSerializer(cart.pay_order(account=request.user, public_token=token)).data)


class WishlistView(AccountView):
    """GET /store/account/wishlist/; POST {product: sku} or {honeycomb_design: id}."""

    def get(self, request):
        from . import cart

        return Response(cart.wishlist(request.user))

    def post(self, request):
        from . import cart

        data = WishlistAddSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        cart.add_to_wishlist(request.user, **data.validated_data)
        return Response(cart.wishlist(request.user), status=201)


class WishlistItemView(AccountView):
    """DELETE /store/account/wishlist/<id>/."""

    def delete(self, request, pk):
        from . import cart

        cart.remove_from_wishlist(request.user, pk)
        return Response(cart.wishlist(request.user))
