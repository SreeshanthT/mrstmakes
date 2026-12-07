from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("products", views.ProductViewSet, basename="product")
router.register("printers", views.PrinterViewSet, basename="printer")
router.register("spools", views.FilamentSpoolViewSet, basename="spool")
router.register("parts", views.ProductPartViewSet, basename="part")
router.register("aliases", views.PartAliasViewSet, basename="alias")
router.register("components", views.ComponentViewSet, basename="component")
router.register("lithophane-sizes", views.LithophaneSizeViewSet, basename="lithophane-size")

urlpatterns = router.urls
