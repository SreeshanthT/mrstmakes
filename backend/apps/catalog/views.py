from rest_framework import viewsets

from apps.core.permissions import ANY, OWNER, PRODUCTION

from .models import FilamentSpool, Printer, Product
from .serializers import FilamentSpoolSerializer, PrinterSerializer, ProductSerializer


class NoDeleteViewSet(viewsets.ModelViewSet):
    # Rows are made inactive, never deleted, so old batches and orders keep their links.
    http_method_names = ["get", "post", "patch", "head", "options"]


class ProductViewSet(NoDeleteViewSet):
    queryset = Product.objects.filter(deleted_at__isnull=True).order_by("sku")
    serializer_class = ProductSerializer
    search_fields = ["sku", "name"]
    roles_by_action = {"list": ANY, "retrieve": ANY, "*": {OWNER}}


class PrinterViewSet(NoDeleteViewSet):
    queryset = Printer.objects.order_by("code")
    serializer_class = PrinterSerializer
    roles_by_action = {"list": ANY, "retrieve": ANY, "*": {OWNER}}


class FilamentSpoolViewSet(NoDeleteViewSet):
    queryset = FilamentSpool.objects.order_by("-id")
    serializer_class = FilamentSpoolSerializer
    roles_by_action = {"list": ANY, "retrieve": ANY, "*": {OWNER, PRODUCTION}}
