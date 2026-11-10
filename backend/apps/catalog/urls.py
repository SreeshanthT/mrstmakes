from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("products", views.ProductViewSet, basename="product")
router.register("printers", views.PrinterViewSet, basename="printer")
router.register("spools", views.FilamentSpoolViewSet, basename="spool")

urlpatterns = router.urls
