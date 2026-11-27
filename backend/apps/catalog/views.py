from apps.core.permissions import crud_perms
from apps.core.viewsets import NoDeleteViewSet

from . import services
from .models import FilamentSpool, Printer, Product
from .serializers import FilamentSpoolSerializer, PrinterSerializer, ProductSerializer


class ProductViewSet(NoDeleteViewSet):
    queryset = Product.objects.filter(deleted_at__isnull=True).order_by("sku")
    serializer_class = ProductSerializer
    search_fields = ["sku", "name"]
    perms_by_action = crud_perms("catalog", "product")


class PrinterViewSet(NoDeleteViewSet):
    queryset = Printer.objects.select_related("live_status").order_by("code")
    serializer_class = PrinterSerializer
    perms_by_action = crud_perms("catalog", "printer")

    def perform_create(self, serializer):
        printer = serializer.save()
        services.audit_connection_change(actor=self.request.user, printer=printer, before=None)

    def perform_update(self, serializer):
        before = {**services.connection_snapshot(serializer.instance), "_code": serializer.instance.access_code_enc}
        printer = serializer.save()
        services.audit_connection_change(actor=self.request.user, printer=printer, before=before)


class FilamentSpoolViewSet(NoDeleteViewSet):
    queryset = FilamentSpool.objects.order_by("-id")
    serializer_class = FilamentSpoolSerializer
    perms_by_action = crud_perms("catalog", "filamentspool")
