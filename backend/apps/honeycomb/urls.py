from django.urls import path
from rest_framework.routers import DefaultRouter

from . import store_views, views

router = DefaultRouter()
router.register("honeycomb/frame-sizes", views.FrameSizeViewSet, basename="honeycomb-frame-size")
router.register("honeycomb/units", views.UnitViewSet, basename="honeycomb-unit")
router.register("honeycomb/designs", views.HoneycombDesignViewSet, basename="honeycomb-design")

urlpatterns = [
    path("store/honeycomb/options/", store_views.OptionsView.as_view(), name="store-honeycomb-options"),
    path("store/honeycomb/estimate/", store_views.EstimateView.as_view(), name="store-honeycomb-estimate"),
    path("store/honeycomb/quotes/", store_views.QuoteCreateView.as_view(), name="store-honeycomb-quote-create"),
    path("store/honeycomb/quotes/<uuid:token>/", store_views.QuoteView.as_view(), name="store-honeycomb-quote"),
    path("store/honeycomb/quotes/<uuid:token>/submit/", store_views.QuoteSubmitView.as_view(),
         name="store-honeycomb-quote-submit"),
    path("store/honeycomb/quotes/<uuid:token>/price/", store_views.QuotePriceView.as_view(),
         name="store-honeycomb-quote-price"),
    path("store/honeycomb/quotes/<uuid:token>/accept/", store_views.QuoteAcceptView.as_view(),
         name="store-honeycomb-quote-accept"),
    path("store/honeycomb/quotes/<uuid:token>/upload-links/", store_views.QuoteUploadLinkView.as_view(),
         name="store-honeycomb-quote-upload-links"),
] + router.urls
