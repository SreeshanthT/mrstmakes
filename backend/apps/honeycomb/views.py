from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.core import storage
from apps.core.permissions import crud_perms
from apps.catalog.bom_views import BomActionsMixin, bom_perms
from apps.core.viewsets import NoDeleteViewSet

from . import services
from .models import FrameSize, HoneycombDesign, HoneycombDesignPrice, HoneycombUnit
from .serializers import DesignPriceSerializer, DesignStockSerializer, FrameSizeSerializer, HoneycombDesignSerializer


class CopyFrameSerializer(serializers.Serializer):
    style = serializers.ChoiceField(choices=FrameSize.Style.values)
    name = serializers.CharField(max_length=60, required=False, allow_blank=True)


class FrameSizeViewSet(BomActionsMixin, NoDeleteViewSet):
    """/honeycomb/frame-sizes/: the frames the store offers (docs/06). Made inactive, never deleted."""

    queryset = FrameSize.objects.select_related("product", "stand_portrait", "stand_landscape").prefetch_related("bom_lines__component") \
        .order_by("sort_order", "id")
    serializer_class = FrameSizeSerializer
    perms_by_action = {**crud_perms("honeycomb", "framesize"), "test_slice": "honeycomb.change_framesize",
                       "copy": "honeycomb.add_framesize", "make_stands": "honeycomb.change_framesize", **bom_perms("honeycomb", "framesize")}

    def get_queryset(self):
        rows = super().get_queryset()
        style = self.request.query_params.get("style")
        return rows.filter(style=style) if style else rows

    @action(detail=True, methods=["post"], url_path="make-stands")
    def make_stands(self, request, pk=None):
        """The frame's desk stands as products of their own (#336), their STLs made on the honeycomb worker."""
        size = self.get_object()
        made = services.make_stands(actor=request.user, size_id=size.pk)
        return Response({**self.get_serializer(FrameSize.objects.get(pk=size.pk)).data,
                         "made": [p.sku for p in made]}, status=201 if made else 200)

    @action(detail=True, methods=["post"])
    def copy(self, request, pk=None):
        """A new frame for another honeycomb product with this one's values and bill of materials (#327)."""
        source = self.get_object()
        data = CopyFrameSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        size, skipped = services.copy_size(actor=request.user, size_id=source.pk, style=data.validated_data["style"],
                                           name=data.validated_data.get("name") or None)
        return Response({**self.get_serializer(FrameSize.objects.get(pk=size.pk)).data, "skipped_bom_lines": skipped},
                        status=201)

    @action(detail=True, methods=["post"], url_path="test-slice")
    def test_slice(self, request, pk=None):
        """Build and slice the reference portrait in this frame, like a customer piece, to check its price."""
        quote = services.start_test_slice(self.get_object())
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


class UnitStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["built", "printing", "done"])


def _unit_row(unit) -> dict:
    order = unit.order_item.order
    spec = unit.frame_spec or {}
    batch = unit.batch
    return {"id": unit.pk, "unit_code": unit.unit_code, "status": unit.status, "legacy_number": unit.legacy_number,
            "order": {"id": order.pk, "order_no": order.order_no, "status": order.status},
            "order_item": unit.order_item_id, "product": unit.order_item.product_id,
            "batch": {"id": batch.pk, "batch_no": batch.batch_no, "status": batch.status} if batch else None,
            "frame": {"name": spec.get("label") or (unit.quote.frame.name if unit.quote and unit.quote.frame else ""),
                      "shape": spec.get("shape"), "orient": spec.get("orient"), "outer_mm": spec.get("outer")},
            "thumb_url": storage.download_url(unit.client_preview_key, services.UNIT_LINK_SECONDS)
            if unit.client_preview_key else None,
            "photo_deleted_at": unit.photo_deleted_at, "created_at": unit.created_at}


def _unit_detail(unit) -> dict:
    from apps.production.models import SlicerProfileVersion

    ids = [pk for pk in (unit.slice_profiles or {}).values() if isinstance(pk, int)]
    found = SlicerProfileVersion.objects.select_related("profile").in_bulk(ids)
    return {**_unit_row(unit), "settings": unit.settings, "frame_spec": unit.frame_spec,
            "build_stats": unit.build_stats,
            "slice_profiles": [{"kind": k, "name": found[pk].profile.name, "number": found[pk].number}
                               for k, pk in (unit.slice_profiles or {}).items() if pk in found],
            "files": services.unit_files(unit)}


class UnitViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """/honeycomb/units/: the honeycomb pieces to print (docs/06): files, status, rebuild."""

    queryset = (HoneycombUnit.objects.select_related("order_item__order", "quote__frame", "batch").order_by("-id"))
    perms_by_action = {"list": "honeycomb.view_honeycombunit", "retrieve": "honeycomb.view_honeycombunit",
                       "set_status": "honeycomb.change_honeycombunit", "rebuild": "honeycomb.change_honeycombunit"}

    def get_queryset(self):
        qs = super().get_queryset()
        status = self.request.query_params.get("status")
        order = self.request.query_params.get("order")
        if status:
            qs = qs.filter(status=status)
        if order and order.isdigit():
            qs = qs.filter(order_item__order_id=int(order))
        batch = self.request.query_params.get("batch")
        if batch is not None:
            qs = qs.filter(batch_id=int(batch)) if batch.isdigit() else qs.none()
        plannable_for = self.request.query_params.get("plannable_for")
        if plannable_for is not None:  # the units a new batch of this product can take (docs/06)
            from apps.production.services import HONEYCOMB, plannable_units

            qs = (qs.filter(pk__in=plannable_units(int(plannable_for), HONEYCOMB).values("pk"))
                  if plannable_for.isdigit() else qs.none())
        return qs

    def list(self, request, *args, **kwargs):
        page = self.paginate_queryset(self.get_queryset())
        rows = [_unit_row(u) for u in (page if page is not None else self.get_queryset())]
        return self.get_paginated_response(rows) if page is not None else Response(rows)

    def retrieve(self, request, *args, **kwargs):
        return Response(_unit_detail(self.get_object()))

    @action(detail=True, methods=["post"], url_path="status")
    def set_status(self, request, pk=None):
        data = UnitStatusSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        unit = services.set_unit_status(actor=request.user, unit_id=self.get_object().pk,
                                        status=data.validated_data["status"])
        return Response(_unit_detail(self.get_queryset().get(pk=unit.pk)))

    @action(detail=True, methods=["post"])
    def rebuild(self, request, pk=None):
        unit = services.start_rebuild(actor=request.user, unit_id=self.get_object().pk)
        return Response(_unit_detail(self.get_queryset().get(pk=unit.pk)), status=202)


DESIGN_PERMS = crud_perms("honeycomb", "honeycombdesign")


class HoneycombDesignViewSet(NoDeleteViewSet):
    """/honeycomb/designs/: the shop's ready-made honeycomb artworks (docs/06; #298). Made inactive, never deleted."""

    queryset = HoneycombDesign.objects.all()
    serializer_class = HoneycombDesignSerializer
    perms_by_action = {**DESIGN_PERMS, "art": DESIGN_PERMS["partial_update"],
                       "confirm_art": DESIGN_PERMS["partial_update"], "prices": DESIGN_PERMS["retrieve"],
                       "set_price": DESIGN_PERMS["partial_update"], "reprice": DESIGN_PERMS["partial_update"],
                       # a new catalogue product: the design's editors who may add products (#361)
                       "stock": "catalog.add_product"}

    def get_queryset(self):
        return services.design_queryset()

    def _answer(self, design, status=200):
        design = services.refresh_design(self.get_queryset().get(pk=design.pk))
        return Response(self.get_serializer(design).data, status=status)

    def list(self, request, *args, **kwargs):
        rows = [services.refresh_design(d) for d in self.get_queryset()]
        page = self.paginate_queryset(rows)
        data = self.get_serializer(page if page is not None else rows, many=True).data
        return self.get_paginated_response(data) if page is not None else Response(data)

    def retrieve(self, request, *args, **kwargs):
        return self._answer(self.get_object())

    def create(self, request, *args, **kwargs):
        data = self.get_serializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = {k: data.validated_data[k] for k in ("name", "description", "orient", "settings")
             if k in data.validated_data}
        return self._answer(services.create_design(actor=request.user, **v), status=201)

    def update(self, request, *args, **kwargs):
        design = self.get_object()
        data = self.get_serializer(design, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        return self._answer(services.update_design(actor=request.user, design_id=design.pk, **data.validated_data))

    @action(detail=True, methods=["post"])
    def art(self, request, pk=None):
        """New artwork, step 1: a signed link to PUT the file to. The current art stays until step 2."""
        design, upload_url = services.start_design_art(actor=request.user, design_id=self.get_object().pk,
                                                       content_type=str(request.data.get("content_type", "")))
        return Response({**self.get_serializer(design).data, "upload_url": upload_url})

    @action(detail=True, methods=["post"], url_path="art/confirm")
    def confirm_art(self, request, pk=None):
        """Step 2: the uploaded file becomes the art; it is prepared, then priced at every frame."""
        return self._answer(services.confirm_design_art(actor=request.user, design_id=self.get_object().pk),
                            status=202)

    @action(detail=True, methods=["get"])
    def prices(self, request, pk=None):
        return Response(services.design_prices(self.get_object()))

    @prices.mapping.patch
    def set_price(self, request, pk=None):
        """The Owner's own price at one frame: {"frame", "price_override"} (null goes back to the sliced price)."""
        design = self.get_object()
        data = DesignPriceSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.set_design_price(actor=request.user, design_id=design.pk, frame_id=data.validated_data["frame"],
                                  price_override=data.validated_data["price_override"])
        return Response(services.design_prices(design))

    @action(detail=True, methods=["post"])
    def stock(self, request, pk=None):
        """Make the design's stock product at one frame ({"frame"}), to print ahead and sell from stock (#361).
        Answers the prices with the new product; a frame that has one answers the same."""
        design = self.get_object()
        if not request.user.has_perm(DESIGN_PERMS["partial_update"]):
            raise PermissionDenied()
        data = DesignStockSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        had = HoneycombDesignPrice.objects.filter(design=design, frame_id=data.validated_data["frame"],
                                                  stock_product__isnull=False).exists()
        services.make_design_stock(actor=request.user, design_id=design.pk, frame_id=data.validated_data["frame"])
        return Response(services.design_prices(design), status=200 if had else 201)

    @action(detail=True, methods=["post"])
    def reprice(self, request, pk=None):
        design = self.get_object()
        services.reprice_design(actor=request.user, design_id=design.pk)
        return Response(services.design_prices(design), status=202)
