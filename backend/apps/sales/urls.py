from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("channels", views.ChannelViewSet, basename="channel")
router.register("customers", views.CustomerViewSet, basename="customer")
router.register("orders", views.OrderViewSet, basename="order")
router.register("listings", views.ListingViewSet, basename="listing")

urlpatterns = router.urls
