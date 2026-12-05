from django.urls import path
from rest_framework.routers import DefaultRouter

from . import hooks, views

urlpatterns = [
    path("store/health/", views.HealthView.as_view(), name="store-health"),
    path("store/payment/", views.PaymentOptionsView.as_view(), name="store-payment"),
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
    path("hooks/razorpay/", hooks.RazorpayHookView.as_view(), name="hook-razorpay"),
]

router = DefaultRouter()
# staff only, outside /store/ (that prefix is open to the store's browser origins, CORS_URLS_REGEX)
router.register("store-showcase", views.StoreShowcaseViewSet, basename="store-showcase")
urlpatterns += router.urls
