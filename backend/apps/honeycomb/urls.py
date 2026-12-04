from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("honeycomb/frame-sizes", views.FrameSizeViewSet, basename="honeycomb-frame-size")

urlpatterns = router.urls
