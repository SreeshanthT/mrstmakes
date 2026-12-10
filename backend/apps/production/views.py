from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.dates import check_order, parse_day
from apps.core.exceptions import DomainError
from apps.core.permissions import VIEW_COSTS, crud_perms
from apps.inventory.serializers import LotSerializer, PartLotSerializer

from . import profiles, services
from .models import PrintBatch, PrintRun, SlicerProfile, SlicerProfileImport
from .serializers import (
    AssignSerializer, BatchCreateSerializer, BatchSerializer, BatchUnitsSerializer, CloseSerializer, QcSerializer, ResolveSerializer,
    RunFinishSerializer, RunQcSerializer, RunSerializer, RunStartSerializer, SlicerImportCreateSerializer,
    SlicerImportSerializer, SlicerProfileCreateSerializer, SlicerProfileEditSerializer, SlicerProfileSerializer,
    SlicerVersionSerializer,
)


class BatchViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet
):
    queryset = (PrintBatch.objects.select_related("product", "product__process_profile", "product__filament_profile")
                .prefetch_related("lithophane_units", "honeycomb_units", "runs__lines__part", "runs__usages", "assignments__printer")
                .order_by("-id"))
    serializer_class = BatchSerializer
    search_fields = ["batch_no", "product__sku"]
    perms_by_action = {
        **crud_perms("production", "printbatch", read_only=True), "create": "production.add_printbatch",
        "cancel": "production.run_printbatch", "qc": "production.qc_printbatch",
        "cost": ("production.view_printbatch", VIEW_COSTS), "summary": "production.view_printbatch",
        "assign_printer": "production.run_printbatch", "runs": "production.run_printbatch",
        "close": "production.qc_printbatch",
        "add_units": "production.add_printbatch", "remove_unit": "production.add_printbatch",
    }

    def get_queryset(self):
        qs = super().get_queryset()
        status = self.request.query_params.get("status")
        return qs.filter(status=status) if status else qs

    def create(self, request, *args, **kwargs):
        data = BatchCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        batch = services.plan_batch(actor=request.user, **data.validated_data)
        return Response(BatchSerializer(batch, context={"request": request}).data, status=201)

    @action(detail=True, methods=["post"], url_path="units")
    def add_units(self, request, pk=None):
        data = BatchUnitsSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        batch = services.add_units_to_batch(actor=request.user, batch_id=pk, unit_ids=data.validated_data["units"])
        return Response(BatchSerializer(self.get_queryset().get(pk=batch.pk), context={"request": request}).data)

    @action(detail=True, methods=["delete"], url_path=r"units/(?P<unit_id>[0-9]+)")
    def remove_unit(self, request, pk=None, unit_id=None):
        batch = services.remove_unit_from_batch(actor=request.user, batch_id=pk, unit_id=int(unit_id))
        return Response(BatchSerializer(self.get_queryset().get(pk=batch.pk), context={"request": request}).data)

    @action(detail=True, methods=["post"], url_path="assign-printer")
    def assign_printer(self, request, pk=None):
        data = AssignSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        slot_spools = {r["slot"]: r["spool"].pk for r in data.validated_data.get("spools", [])}
        services.assign_printer(actor=request.user, printer_id=data.validated_data["printer"].pk, batch_id=pk,
                                slot_spools=slot_spools)
        return Response(BatchSerializer(self.queryset.get(pk=pk), context={"request": request}).data)

    @action(detail=True, methods=["post"])
    def runs(self, request, pk=None):
        data = RunStartSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        run = services.start_run(actor=request.user, batch_id=pk, printer_id=data.validated_data["printer"].pk,
                                 started_at=data.validated_data.get("started_at"))
        return Response(RunSerializer(RunViewSet.queryset.get(pk=run.pk), context={"request": request}).data,
                        status=201)

    @action(detail=True, methods=["post"])
    def qc(self, request, pk=None):
        if {"qty_good", "qty_rejected"} & set(request.data):  # an old client: never close with every unit passed
            raise DomainError("unit_qc_required", "Lithophane batches are checked per unit: send rejected_units",
                              status_code=400)
        data = QcSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        batch = services.qc_batch(actor=request.user, batch_id=pk, **data.validated_data)
        # a lithophane batch: no stock lot, each unit belongs to its order
        return Response({"batch": BatchSerializer(self.queryset.get(pk=batch.pk), context={"request": request}).data,
                         "lot": None})

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        return Response(BatchSerializer(services.cancel_batch(actor=request.user, batch_id=pk), context={"request": request}).data)

    @action(detail=True, methods=["get"])
    def cost(self, request, pk=None):
        return Response(services.batch_costing(self.get_object()))

    @action(detail=True, methods=["post"])
    def close(self, request, pk=None):
        data = CloseSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        batch, lot, parts = services.close_batch(actor=request.user, batch_id=pk, **data.validated_data)
        context = {"request": request}
        return Response({"batch": BatchSerializer(self.queryset.get(pk=batch.pk), context=context).data,
                         "lot": LotSerializer(lot, context=context).data if lot else None,
                         "part_lots": PartLotSerializer(parts, many=True, context=context).data})

    @action(detail=True, methods=["get"])
    def summary(self, request, pk=None):
        return Response(services.batch_summary(self.get_object()))


class RunViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Print runs (docs/06): listed and read here, started under their batch, finished and cancelled here."""

    queryset = (PrintRun.objects.select_related("printer", "batch")
                .prefetch_related("lines__part", "usages").order_by("-started_at", "-id"))
    serializer_class = RunSerializer
    perms_by_action = {"list": "production.view_printbatch", "retrieve": "production.view_printbatch",
                       "finish": "production.run_printbatch", "cancel": "production.run_printbatch",
                       "resolve": "production.run_printbatch", "qc": "production.qc_printbatch"}

    def get_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        for name, field in (("batch", "batch_id"), ("printer", "printer_id"), ("status", "status")):
            value = params.get(name)
            if value:
                if field.endswith("_id") and not value.isdigit():
                    return qs.none()
                qs = qs.filter(**{field: value})
        return qs

    def answer(self, run_id):
        return Response(RunSerializer(self.queryset.get(pk=run_id), context={"request": self.request}).data)

    @action(detail=True, methods=["post"])
    def finish(self, request, pk=None):
        data = RunFinishSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        run = services.finish_run(actor=request.user, run_id=pk, ended_at=v["ended_at"], outcome=v["outcome"],
                                  spools=v.get("spools", []), lines=v.get("lines"), qty=v.get("qty"))
        return self.answer(run.pk)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        run = services.cancel_run(actor=request.user, run_id=pk)
        return self.answer(run.pk)

    @action(detail=True, methods=["post"])
    def qc(self, request, pk=None):
        data = RunQcSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        run = services.qc_run(actor=request.user, run_id=pk, lines=data.validated_data.get("lines"))
        return self.answer(run.pk)

    @action(detail=True, methods=["post"])
    def resolve(self, request, pk=None):
        data = ResolveSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        run = services.resolve_run(actor=request.user, run_id=pk, parts=data.validated_data["parts"],
                                   remember=data.validated_data["remember"])
        return self.answer(run.pk)



class WasteReportView(APIView):
    """GET /reports/waste/?from=&to=&product=: the waste in money for a period (docs/06)."""

    perms_by_action = {"get": VIEW_COSTS}

    def get(self, request):
        from django.utils import timezone

        from apps.catalog.models import Product

        params = request.query_params
        today = timezone.localdate()
        date_from = parse_day(params, "from", today.replace(day=1))
        date_to = parse_day(params, "to", today)
        check_order(date_from, date_to)
        product = None
        if params.get("product"):
            product = Product.objects.filter(pk=params["product"]).first() if params["product"].isdigit() else None
            if product is None:
                raise DomainError("validation_error", "Some inputs are not valid", {"product": ["Unknown product."]},
                                  status_code=400)
        return Response(services.waste_report(date_from, date_to, product=product))


# ---- slicer profiles (docs/06 "/slicer-profiles/"; #238) -------------------------------------------------------

PROFILE_PERMS = crud_perms("production", "slicerprofile")


class SlicerProfileViewSet(viewsets.ViewSet):
    """Versioned slicer presets: list, create, edit (each change of settings saves a new version), import a
    Bambu Studio preset. Never deleted (made inactive)."""

    perms_by_action = {**PROFILE_PERMS, "versions": PROFILE_PERMS["retrieve"],
                       "current_settings": PROFILE_PERMS["retrieve"], "fields": PROFILE_PERMS["list"],
                       "import_preset": PROFILE_PERMS["create"], "defaults": PROFILE_PERMS["list"],
                       "set_defaults": PROFILE_PERMS["update"],
                       # no PUT or DELETE (made inactive, never deleted): 405 for those who may change, 403 otherwise
                       "put": PROFILE_PERMS["update"], "delete": PROFILE_PERMS["update"]}
    http_method_names = ["get", "post", "patch", "head", "options"]

    def _get(self, pk):
        from django.http import Http404

        profile = SlicerProfile.objects.select_related("current__created_by").filter(pk=pk).first()
        if profile is None:
            raise Http404
        return profile

    def list(self, request):
        rows = SlicerProfile.objects.select_related("current__created_by").order_by("kind", "name")
        return Response(SlicerProfileSerializer(rows, many=True).data)

    def retrieve(self, request, pk=None):
        return Response(SlicerProfileSerializer(self._get(pk)).data)

    def create(self, request):
        data = SlicerProfileCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        profile = profiles.create_profile(actor=request.user, **data.validated_data)
        return Response(SlicerProfileSerializer(self._get(profile.pk)).data, status=201)

    def partial_update(self, request, pk=None):
        data = SlicerProfileEditSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        profile = profiles.edit_profile(actor=request.user, profile=self._get(pk), **data.validated_data)
        return Response(SlicerProfileSerializer(self._get(profile.pk)).data)

    @action(detail=True, methods=["get"])
    def versions(self, request, pk=None):
        rows = self._get(pk).versions.select_related("created_by").order_by("-number")
        return Response(SlicerVersionSerializer(rows, many=True).data)

    @action(detail=True, methods=["get"], url_path="settings")
    def current_settings(self, request, pk=None):
        profile = self._get(pk)
        return Response({"version": profile.current.number if profile.current else None,
                         "settings": profile.current.settings if profile.current else {}})

    @action(detail=False, methods=["get"])
    def fields(self, request):
        return Response({"curated": profiles.CURATED, "base_presets": profiles.base_presets()})

    @action(detail=False, methods=["get"])
    def defaults(self, request):
        """The default profile per product type ({key: profile id or null})."""
        return Response(profiles.defaults())

    @defaults.mapping.patch
    def set_defaults(self, request):
        return Response(profiles.set_defaults(actor=request.user, changes=request.data))

    @action(detail=False, methods=["post"], url_path="import")
    def import_preset(self, request):
        data = SlicerImportCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        row = profiles.start_import(actor=request.user, **data.validated_data)
        row.refresh_from_db()
        return Response(SlicerImportSerializer(row).data, status=202)


class SlicerProfileImportViewSet(mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    queryset = SlicerProfileImport.objects.all()
    serializer_class = SlicerImportSerializer
    perms_by_action = {"retrieve": PROFILE_PERMS["create"]}
