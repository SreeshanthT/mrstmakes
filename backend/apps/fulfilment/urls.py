from django.urls import path
from rest_framework.routers import DefaultRouter

from . import hooks, views

router = DefaultRouter()
router.register("shipments", views.ShipmentViewSet, basename="shipment")
router.register("lithophane", views.LithophaneViewSet, basename="lithophane")

urlpatterns = router.urls + [
    path("hooks/shipping/", hooks.ShippingHookView.as_view(), name="hook-shipping"),
]
