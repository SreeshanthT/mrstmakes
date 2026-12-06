from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("lots", views.LotViewSet, basename="lot")
router.register("part-stock", views.PartStockViewSet, basename="part-stock")

urlpatterns = [path("stock/", views.StockView.as_view())] + router.urls
