from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.exceptions import DomainError
from apps.core.permissions import VIEW_COSTS, crud_perms
from apps.inventory.serializers import LotSerializer, PartLotSerializer

from . import services
from .models import PrintBatch, PrintRun
from .serializers import (
    AssignSerializer, BatchCreateSerializer, CloseSerializer, BatchSerializer, FinishSerializer, QcSerializer, RunFinishSerializer,
    ResolveSerializer, RunQcSerializer, RunSerializer, RunStartSerializer, StartSerializer,
)


class BatchViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet
):
    queryset = (PrintBatch.objects.select_related("printer", "product")
                .prefetch_related("lithophane_units", "runs__lines__part", "runs__usages", "assignments__printer")
                .order_by("-id"))
    serializer_class = BatchSerializer
    search_fields = ["batch_no", "product__sku"]
    perms_by_action = {
        **crud_perms("production", "printbatch", read_only=True), "create": "production.add_printbatch",
        "start": "production.run_printbatch", "finish": "production.run_printbatch",
        "cancel": "production.run_printbatch", "qc": "production.qc_printbatch",
        "cost": ("production.view_printbatch", VIEW_COSTS), "summary": "production.view_printbatch",
        "assign_printer": "production.run_printbatch", "runs": "production.run_printbatch",
        "close": "production.qc_printbatch",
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
    def start(self, request, pk=None):
        data = StartSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        slot_spools = {r["slot"]: r["spool"].pk for r in data.validated_data.get("spools", [])}
        batch = services.start_batch(actor=request.user, batch_id=pk, slot_spools=slot_spools)
        return Response(BatchSerializer(batch, context={"request": request}).data)

    @action(detail=True, methods=["post"])
    def finish(self, request, pk=None):
        data = FinishSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        batch = services.finish_batch(actor=request.user, batch_id=pk, **data.validated_data)
        return Response(BatchSerializer(batch, context={"request": request}).data)

    @action(detail=True, methods=["post"])
    def qc(self, request, pk=None):
        data = QcSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        batch, lot = services.qc_batch(actor=request.user, batch_id=pk, **data.validated_data)
        return Response({"batch": BatchSerializer(batch, context={"request": request}).data, "lot": LotSerializer(lot, context={"request": request}).data if lot else None})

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
        import datetime

        from django.utils import timezone

        from apps.catalog.models import Product

        params = request.query_params
        today = timezone.localdate()
        dates = {}
        for name, default in (("from", today.replace(day=1)), ("to", today)):
            try:
                dates[name] = datetime.date.fromisoformat(params[name]) if params.get(name) else default
            except ValueError:
                raise DomainError("validation_error", "Some inputs are not valid", {name: ["Use YYYY-MM-DD."]},
                                  status_code=400) from None
            if not datetime.date(2000, 1, 1) <= dates[name] <= datetime.date(2999, 12, 31):
                raise DomainError("validation_error", "Some inputs are not valid", {name: ["Out of range."]},
                                  status_code=400)
        date_from, date_to = dates["from"], dates["to"]
        if date_from > date_to:
            raise DomainError("validation_error", "Some inputs are not valid", {"from": ["After 'to'."]},
                              status_code=400)
        product = None
        if params.get("product"):
            product = Product.objects.filter(pk=params["product"]).first() if params["product"].isdigit() else None
            if product is None:
                raise DomainError("validation_error", "Some inputs are not valid", {"product": ["Unknown product."]},
                                  status_code=400)
        return Response(services.waste_report(date_from, date_to, product=product))
