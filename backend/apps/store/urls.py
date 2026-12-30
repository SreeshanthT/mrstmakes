from django.urls import path
from rest_framework.routers import DefaultRouter

from . import hooks, views

urlpatterns = [
    path("store/health/", views.HealthView.as_view(), name="store-health"),
    path("store/payment/", views.PaymentOptionsView.as_view(), name="store-payment"),
    path("store/photo-products/", views.PhotoProductsView.as_view(), name="store-photo-products"),
    path("store/lithophane/options/", views.LithophaneOptionsView.as_view(), name="store-lithophane-options"),
    path("store/lithophane/estimate/", views.LithophaneEstimateView.as_view(), name="store-lithophane-estimate"),
    path("store/lithophane/quotes/", views.QuoteCreateView.as_view(), name="store-quote-create"),
    path("store/lithophane/quotes/<uuid:token>/", views.QuoteView.as_view(), name="store-quote"),
    path("store/lithophane/quotes/<uuid:token>/accept/", views.QuoteAcceptView.as_view(), name="store-quote-accept"),
    path("store/lithophane/quotes/<uuid:token>/submit/", views.QuoteSubmitView.as_view(), name="store-quote-submit"),
    path("store/lithophane/quotes/<uuid:token>/upload-links/", views.QuoteUploadLinksView.as_view(),
         name="store-quote-upload-links"),
    path("store/designs/", views.StoreDesignsView.as_view(), name="store-designs"),
    path("store/home/", views.StoreHomeView.as_view(), name="store-home"),
    path("store/orders/", views.StoreOrderCreateView.as_view(), name="store-order-create"),
    path("store/orders/<uuid:token>/", views.StoreOrderView.as_view(), name="store-order"),
    path("store/account/", views.AccountMeView.as_view(), name="store-account"),
    path("store/account/code/", views.AccountCodeView.as_view(), name="store-account-code"),
    path("store/account/verify/", views.AccountVerifyView.as_view(), name="store-account-verify"),
    path("store/account/login/", views.AccountLoginView.as_view(), name="store-account-login"),
    path("store/account/logout/", views.AccountLogoutView.as_view(), name="store-account-logout"),
    path("store/account/password/", views.AccountPasswordView.as_view(), name="store-account-password"),
    path("store/account/addresses/", views.AccountAddressesView.as_view(), name="store-account-addresses"),
    path("store/account/addresses/<int:pk>/", views.AccountAddressView.as_view(), name="store-account-address"),
    path("store/account/orders/", views.AccountOrdersView.as_view(), name="store-account-orders"),
    path("store/account/orders/<uuid:token>/pay/", views.AccountOrderPayView.as_view(),
         name="store-account-order-pay"),
    path("store/shop/", views.ShopView.as_view(), name="store-shop"),
    path("store/shop/<str:sku>/", views.ShopProductView.as_view(), name="store-shop-product"),
    path("store/cart/", views.CartView.as_view(), name="store-cart"),
    path("store/cart/merge/", views.CartMergeView.as_view(), name="store-cart-merge"),
    path("store/cart/checkout/", views.CartCheckoutView.as_view(), name="store-cart-checkout"),
    path("store/cart/<int:pk>/", views.CartLineView.as_view(), name="store-cart-line"),
    path("store/account/wishlist/", views.WishlistView.as_view(), name="store-wishlist"),
    path("store/account/wishlist/<int:pk>/", views.WishlistItemView.as_view(), name="store-wishlist-item"),
    path("hooks/razorpay/", hooks.RazorpayHookView.as_view(), name="hook-razorpay"),
]

router = DefaultRouter()
# staff only, outside /store/ (that prefix is open to the store's browser origins, CORS_URLS_REGEX)
router.register("store-showcase", views.StoreShowcaseViewSet, basename="store-showcase")
urlpatterns += router.urls
