from django.db import transaction
from django.db.models.functions import Lower
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response

from apps.core.permissions import crud_perms
from apps.core.viewsets import NoDeleteViewSet

from . import services
from .bom_views import BomActionsMixin, bom_perms
from .models import Component, DesignSlice, FilamentSpool, LithophaneSize, PartAlias, Printer, Product, ProductPart
from .serializers import (
    ComponentSerializer, DesignCreateSerializer, DesignPriceSerializer, DesignStockSerializer, DesignRowSerializer, DesignSliceSerializer, FilamentSpoolSerializer, LithophaneSizeSerializer,
    PartAliasSerializer, PrinterSerializer, ProductPartSerializer, ProductSerializer,
)

PART_PERMS = {"view": "catalog.view_productpart", "add": "catalog.add_productpart",
              "change": "catalog.change_productpart"}


class ProductViewSet(NoDeleteViewSet):
    queryset = Product.objects.filter(deleted_at__isnull=True).order_by("sku")
    serializer_class = ProductSerializer
    search_fields = ["sku", "name"]
    perms_by_action = {**crud_perms("catalog", "product"), "parts": PART_PERMS["view"], "add_part": PART_PERMS["add"],
                       "design_image": "catalog.change_product", "confirm_design_image": "catalog.change_product",
                       "slice_design": "catalog.change_product", "design_slices": "catalog.view_product",
                       "set_design_price": "catalog.change_product", "designs": "catalog.view_product",
                       "slice_stock": "catalog.add_product",  # a new catalogue product (#362)
                       "create_design": "catalog.add_product", "images": "catalog.change_product",
                       "image": "catalog.change_product", "confirm_image": "catalog.change_product",
                       "upload_file": "catalog.change_product", "confirm_file": "catalog.change_product",
                       "shop": "catalog.price_product"}

    # DELETE is for a photo only (#335): the product itself is never deleted (405, as before)
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def destroy(self, request, *args, **kwargs):
        from rest_framework.exceptions import MethodNotAllowed

        raise MethodNotAllowed(request.method)

    def get_queryset(self):
        return super().get_queryset().prefetch_related("images")

    def _answer(self, product_id):
        return Response(ProductSerializer(Product.objects.prefetch_related("images").get(pk=product_id),
                                          context=self.get_serializer_context()).data)

    @action(detail=True, methods=["post"])
    def shop(self, request, pk=None):
        """The shop (#338, the Owner): {"store_price"?: "499.00" | null, "shop_published"?: bool}."""
        from . import shop
        from .serializers import ShopSerializer

        data = ShopSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        shop.set_shop(actor=request.user, product_id=self.get_object().pk, **data.validated_data)
        return self._answer(pk)

    @action(detail=True, methods=["post"])
    def images(self, request, pk=None):
        """A new photo, step 1 (#335): {content_type, alt?} -> the photo's id and a link to PUT the file to."""
        from . import media

        image, upload_url = media.start_image(actor=request.user, product_id=self.get_object().pk,
                                              content_type=str(request.data.get("content_type", "")),
                                              alt=request.data.get("alt", ""))
        return Response({"id": image.id, "upload_url": upload_url})

    @action(detail=True, methods=["post"], url_path=r"images/(?P<image_id>\d+)/confirm")
    def confirm_image(self, request, pk=None, image_id=None):
        from . import media

        product = self.get_object()
        media.confirm_image(actor=request.user, product_id=product.pk, image_id=int(image_id))
        return self._answer(product.pk)

    @action(detail=True, methods=["patch", "delete"], url_path=r"images/(?P<image_id>\d+)")
    def image(self, request, pk=None, image_id=None):
        """Change a photo's alt text or position, or remove it."""
        from . import media

        product = self.get_object()
        if request.method == "DELETE":
            media.remove_image(actor=request.user, product_id=product.pk, image_id=int(image_id))
        else:
            order = request.data.get("sort_order")
            if order is not None and (not isinstance(order, int) or isinstance(order, bool) or not 0 <= order <= 100000):
                from apps.core.exceptions import DomainError
                raise DomainError("validation_error", "Some inputs are not valid",
                                  {"sort_order": ["A whole number, 0 to 100000."]}, status_code=400)
            media.update_image(actor=request.user, product_id=product.pk, image_id=int(image_id),
                               alt=request.data.get("alt"), sort_order=order)
        return self._answer(product.pk)

    @action(detail=True, methods=["post"], url_path=r"(?P<kind>stl|sliced)")
    def upload_file(self, request, pk=None, kind=None):
        """A new STL or sliced .3mf, step 1: a link to PUT the file to; the current one stays until step 2."""
        from . import media

        upload_url = media.start_file(actor=request.user, product_id=self.get_object().pk, kind=kind,
                                      content_type=str(request.data.get("content_type", "")))
        return Response({"upload_url": upload_url})

    @action(detail=True, methods=["post"], url_path=r"(?P<kind>stl|sliced)/confirm")
    def confirm_file(self, request, pk=None, kind=None):
        """Step 2: the STL replaces the old one; a sliced file's grams and minutes per unit fill the product's."""
        from . import media

        product = self.get_object()
        (media.confirm_stl if kind == "stl" else media.confirm_sliced)(actor=request.user, product_id=product.pk)
        return self._answer(product.pk)

    def perform_create(self, serializer):
        product = serializer.save()
        services.audit_product_change(actor=self.request.user, product=product, before=None)

    @transaction.atomic
    def perform_update(self, serializer):
        before = services.product_snapshot(serializer.instance)
        product = serializer.save()
        if "units_per_plate" in serializer.validated_data:  # the per-unit figures follow (#335)
            from . import media

            media.per_unit(product)
            product.save(update_fields=["weight_g", "print_minutes", "updated_at"])
        services.audit_product_change(actor=self.request.user, product=product, before=before)
        from .shop import unlist_if_unlistable

        unlist_if_unlistable(actor=self.request.user, product=product)  # e.g. made inactive: off the shop (#338)
        if not product.is_design:
            services.drop_design_image(actor=self.request.user, product=product)

    @action(detail=False, methods=["get"])
    def designs(self, request):
        """The ready-made designs for the admin list: store position, sizes ready and the lowest price."""
        rows = services.design_rows()
        page = self.paginate_queryset(rows)
        if page is not None:
            return self.get_paginated_response(DesignRowSerializer(page, many=True).data)
        return Response(DesignRowSerializer(rows, many=True).data)

    @designs.mapping.post
    def create_design(self, request):
        """A new design by name: the unit-tracked lithophane product behind it is made with its own SKU."""
        data = DesignCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        product = services.create_design(actor=request.user, **data.validated_data)
        return Response(ProductSerializer(product).data, status=201)

    @action(detail=True, methods=["get"])
    def parts(self, request, pk=None):
        product = self.get_object()
        rows = ProductPart.objects.filter(product=product).prefetch_related("aliases").order_by("id")
        return Response(ProductPartSerializer(rows, many=True).data)

    @action(detail=True, methods=["post"], url_path="design-image")
    def design_image(self, request, pk=None):
        """New artwork, step 1: a signed link to PUT the file to. The current image stays until step 2."""
        product = self.get_object()
        product, upload_url = services.start_design_image(
            actor=request.user, product_id=product.pk, content_type=str(request.data.get("content_type", "")))
        return Response({**ProductSerializer(product).data, "upload_url": upload_url})

    @action(detail=True, methods=["post"], url_path="design-image/confirm")
    def confirm_design_image(self, request, pk=None):
        """New artwork, step 2: once the file is uploaded it becomes the design's image."""
        product = self.get_object()
        product = services.confirm_design_image(actor=request.user, product_id=product.pk)
        return Response(ProductSerializer(product).data)

    def _slices(self, product):
        from apps.store.services import fail_stuck_design_slices

        fail_stuck_design_slices(product.pk)
        from apps.inventory.services import available_by_product

        rows = list(DesignSlice.objects.filter(product=product).select_related("size", "stock_product")
                    .order_by("size__sort_order", "size_id"))
        available = available_by_product({r.stock_product_id for r in rows if r.stock_product_id})
        return DesignSliceSerializer(rows, many=True, context={"request": self.request, "available": available}).data

    @action(detail=True, methods=["post"], url_path="slice-design")
    def slice_design(self, request, pk=None):
        """Slice the design at every active size on the slicer worker; answers 202 with the slices."""
        product = self.get_object()
        services.start_design_slices(actor=request.user, product_id=product.pk)
        return Response(self._slices(product), status=202)

    @action(detail=True, methods=["get"], url_path="design-slices")
    def design_slices(self, request, pk=None):
        return Response(self._slices(self.get_object()))

    @action(detail=True, methods=["post"], url_path="design-slices/stock")
    def slice_stock(self, request, pk=None):
        """Make the design's stock product at one size ({"slice"}), to print ahead and sell from stock (#362).
        201 with the slices; a size that has one answers 200."""
        product = self.get_object()
        if not request.user.has_perm("catalog.change_product"):  # editing the design too, as for honeycomb (#361)
            raise PermissionDenied()
        data = DesignStockSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        had = DesignSlice.objects.filter(pk=data.validated_data["slice"], product=product,
                                         stock_product__isnull=False).exists()
        services.make_slice_stock(actor=request.user, product_id=product.pk, slice_id=data.validated_data["slice"])
        return Response(self._slices(product), status=200 if had else 201)

    @design_slices.mapping.patch
    def set_design_price(self, request, pk=None):
        """The Owner's own price for one size: {"slice", "price_override"} (null goes back to the suggestion)."""
        product = self.get_object()
        data = DesignPriceSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        row = services.set_design_price(actor=request.user, product_id=product.pk, slice_id=data.validated_data["slice"],
                                        price_override=data.validated_data["price_override"])
        return Response(DesignSliceSerializer(row, context={"request": request}).data)

    @parts.mapping.post
    def add_part(self, request, pk=None):
        product = self.get_object()
        data = ProductPartSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        part = services.create_part(actor=request.user, product_id=product.pk, **data.validated_data)
        return Response(ProductPartSerializer(part).data, status=201)


class PrinterViewSet(NoDeleteViewSet):
    queryset = Printer.objects.select_related("live_status", "assignment__batch").order_by("code")
    serializer_class = PrinterSerializer
    perms_by_action = {**crud_perms("catalog", "printer"), "unassign": "production.run_printbatch"}

    @action(detail=True, methods=["post"])
    def unassign(self, request, pk=None):
        from apps.production import services as production

        production.unassign_printer(actor=request.user, printer_id=pk)
        return Response(PrinterSerializer(self.get_queryset().get(pk=pk), context={"request": request}).data)

    def perform_create(self, serializer):
        printer = serializer.save()
        services.audit_connection_change(actor=self.request.user, printer=printer, before=None)

    def perform_update(self, serializer):
        before = {**services.connection_snapshot(serializer.instance), "_code": serializer.instance.access_code_enc}
        printer = serializer.save()
        services.audit_connection_change(actor=self.request.user, printer=printer, before=before)
        if not printer.active:  # an inactive printer prints for no batch
            from apps.production import services as production

            production.unassign_printer(actor=self.request.user, printer_id=printer.pk, reason="printer deactivated")


class FilamentSpoolViewSet(NoDeleteViewSet):
    queryset = FilamentSpool.objects.order_by("-id")
    serializer_class = FilamentSpoolSerializer
    perms_by_action = crud_perms("catalog", "filamentspool")


class ProductPartViewSet(mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """A product's parts: listed and added under /products/{id}/parts/, read and changed here."""

    queryset = ProductPart.objects.filter(product__deleted_at__isnull=True).select_related("product") \
        .prefetch_related("aliases")
    serializer_class = ProductPartSerializer
    perms_by_action = {"retrieve": PART_PERMS["view"], "partial_update": PART_PERMS["change"],
                       "aliases": PART_PERMS["view"], "add_alias": PART_PERMS["change"]}

    def partial_update(self, request, pk=None):
        part = self.get_object()
        data = ProductPartSerializer(part, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        part = services.update_part(actor=request.user, part_id=part.pk, **data.validated_data)
        return Response(ProductPartSerializer(self.get_queryset().get(pk=part.pk)).data)

    @action(detail=True, methods=["get"])
    def aliases(self, request, pk=None):
        part = self.get_object()
        return Response(PartAliasSerializer(part.aliases.order_by("alias"), many=True).data)

    @aliases.mapping.post
    def add_alias(self, request, pk=None):
        part = self.get_object()
        data = PartAliasSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        row = services.add_alias(actor=request.user, part_id=part.pk, alias=data.validated_data["alias"])
        return Response(PartAliasSerializer(row).data, status=201)


class PartAliasViewSet(viewsets.GenericViewSet):
    """DELETE /aliases/{id}/: forget a remembered object name."""

    queryset = PartAlias.objects.all()
    perms_by_action = {"destroy": PART_PERMS["change"]}

    def destroy(self, request, pk=None):
        row = get_object_or_404(self.get_queryset(), pk=pk)
        services.remove_alias(actor=request.user, alias_id=row.pk)
        return Response(status=204)


class LithophaneSizeViewSet(BomActionsMixin, NoDeleteViewSet):
    """/lithophane-sizes/: the flat sizes the store offers (docs/06). Made inactive, never deleted."""

    queryset = LithophaneSize.objects.select_related("product").prefetch_related("bom_lines__component") \
        .order_by("sort_order", "id")
    serializer_class = LithophaneSizeSerializer
    perms_by_action = {**crud_perms("catalog", "lithophanesize"), "test_slice": "catalog.change_lithophanesize",
                       **bom_perms("catalog", "lithophanesize")}

    @action(detail=True, methods=["post"], url_path="test-slice")
    def test_slice(self, request, pk=None):
        """Slice the bundled sample photo at this size, like a customer quote, to check its price."""
        from apps.store.services import start_test_slice

        quote = start_test_slice(self.get_object())
        return Response({"token": str(quote.token), "status": quote.status}, status=202)

    def create(self, request, *args, **kwargs):
        data = self.get_serializer(data=request.data)
        data.is_valid(raise_exception=True)
        size = services.create_size(actor=request.user, **data.validated_data)
        return Response(self.get_serializer(self.get_queryset().get(pk=size.pk)).data, status=201)

    def update(self, request, *args, **kwargs):
        size = self.get_object()
        data = self.get_serializer(size, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        size = services.update_size(actor=request.user, size_id=size.pk, **data.validated_data)
        return Response(self.get_serializer(self.get_queryset().get(pk=size.pk)).data)


class ComponentViewSet(NoDeleteViewSet):
    """/components/: bought parts and their cost per unit (docs/06; #317). Made inactive, never deleted."""

    serializer_class = ComponentSerializer
    perms_by_action = crud_perms("catalog", "component")

    def get_queryset(self):
        rows = Component.objects.order_by(Lower("name"), "id")
        active = self.request.query_params.get("active")
        if active in ("true", "false"):
            rows = rows.filter(active=active == "true")
        return rows

    def create(self, request, *args, **kwargs):
        data = self.get_serializer(data=request.data)
        data.is_valid(raise_exception=True)
        row = services.create_component(actor=request.user, **data.validated_data)
        return Response(self.get_serializer(row).data, status=201)

    def update(self, request, *args, **kwargs):
        row = self.get_object()
        data = self.get_serializer(row, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        row = services.update_component(actor=request.user, component_id=row.pk, **data.validated_data)
        return Response(self.get_serializer(row).data)
