"""The bill-of-materials endpoints shared by lithophane sizes and honeycomb frames (docs/06; #318, #319):
GET/POST `{size}/bom/`, PATCH/DELETE `{size}/bom/{line}/`, and a printed part's sliced file in two steps,
POST `{size}/bom/{line}/file/` then `{size}/bom/{line}/file/confirm/`. Reading needs the size's view permission,
editing its change permission; costs only with core.view_costs."""
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import MethodNotAllowed, PermissionDenied
from rest_framework.response import Response

from apps.core.exceptions import DomainError
from apps.core.permissions import can_see_costs

from . import bom
from .models import BomLine


def bom_perms(app_label: str, model: str) -> dict:
    change = f"{app_label}.change_{model}"
    return {"bom": f"{app_label}.view_{model}", "add_bom_line": change, "bom_line": change,
            "bom_line_file": change, "confirm_bom_line_file": change}


class BomLineInput(serializers.Serializer):
    component = serializers.IntegerField()
    qty = serializers.DecimalField(max_digits=10, decimal_places=3)
    sort_order = serializers.IntegerField(min_value=0, max_value=100000, required=False)


class PrintedPartInput(serializers.Serializer):
    name = serializers.CharField(max_length=200, allow_blank=True)
    source = serializers.ChoiceField(choices=["typed", "file"])
    grams = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0, required=False)
    minutes = serializers.IntegerField(min_value=0, max_value=100000, required=False)
    filament_cost_per_kg = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0, required=False,
                                                    allow_null=True)
    sort_order = serializers.IntegerField(min_value=0, max_value=100000, required=False)


class BomLineChange(serializers.Serializer):
    qty = serializers.DecimalField(max_digits=10, decimal_places=3, required=False)
    sort_order = serializers.IntegerField(min_value=0, max_value=100000, required=False)
    name = serializers.CharField(max_length=200, allow_blank=True, required=False)
    source = serializers.ChoiceField(choices=["typed", "file"], required=False)
    grams = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0, required=False)
    minutes = serializers.IntegerField(min_value=0, max_value=100000, required=False)
    filament_cost_per_kg = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0, required=False,
                                                    allow_null=True)


def _printed_row(line, costs: bool, cost) -> dict:
    row = {"id": line.id, "kind": line.kind, "name": line.name, "source": line.source,
           "grams": None if line.grams is None else str(line.grams), "minutes": line.minutes,
           "has_file": bool(line.sliced_3mf_key), "sort_order": line.sort_order}
    if costs:
        row |= {"filament_cost_per_kg": None if line.filament_cost_per_kg is None else str(line.filament_cost_per_kg),
                "line_cost": None if cost is None else str(cost)}
    return row


def bom_answer(owner, context) -> dict:
    """The list with, when costs may be seen, each line's cost, `components_cost`, `printed_cost` and `total_cost`.
    A printed part's cost needs the store pricing printer and a tariff: without them its cost and the printed and
    total costs are null, and `cost_problem` says why."""
    from django.utils import timezone

    costs = can_see_costs(context)
    loaded = list(bom.lines(owner))
    now = timezone.now()  # one moment for every printed part, so they add up
    printed_costs, problem = {}, None
    printed = None
    if costs:
        try:
            printed_costs = {line.id: bom.printed_line_cost(line, now) for line in loaded
                             if line.kind == BomLine.Kind.PRINTED}
            printed = bom.printed_cost(owner, loaded, now)
        except DomainError as exc:
            problem = exc.message
    rows = []
    for line in loaded:
        if line.kind == BomLine.Kind.PRINTED:
            rows.append(_printed_row(line, costs, printed_costs.get(line.id)))
            continue
        row = {"id": line.id, "kind": line.kind, "component": line.component_id,
               "component_name": line.component.name, "unit": line.component.unit,
               "component_active": line.component.active, "qty": format(line.qty, "f"),
               "sort_order": line.sort_order}
        if costs:
            row |= {"unit_cost": str(line.component.unit_cost), "line_cost": str(bom.line_cost(line))}
        rows.append(row)
    answer = {"lines": rows}
    if costs:
        components = bom.components_cost(owner, loaded)
        answer |= {"components_cost": str(components), "printed_cost": None if printed is None else str(printed),
                   "total_cost": None if printed is None else str(components + printed), "cost_problem": problem}
    return answer


def _no_cost_without_view_costs(data: dict, context) -> None:
    """A printed part's filament price is a cost: setting it needs core.view_costs, like reading it."""
    if "filament_cost_per_kg" in data and not can_see_costs(context):
        raise PermissionDenied("Changing a filament cost needs the right to see costs.")


class BomActionsMixin:
    """Add to a size viewset whose objects own bills of materials; merge `bom_perms` into its perms_by_action.
    DELETE is allowed for a bill-of-materials line only: the size itself is never deleted (405, as before)."""

    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def destroy(self, request, *args, **kwargs):
        raise MethodNotAllowed(request.method)

    @action(detail=True, methods=["get"], url_path="bom")
    def bom(self, request, pk=None):
        return Response(bom_answer(self.get_object(), self.get_serializer_context()))

    @bom.mapping.post
    def add_bom_line(self, request, pk=None):
        """A component (`{component, qty}`) or, with `kind: "printed"`, a printed part
        (`{name, source, grams?, minutes?, filament_cost_per_kg?}`)."""
        owner = self.get_object()
        kind = request.data.get("kind", "component") if hasattr(request.data, "get") else "component"
        if kind == "printed":
            data = PrintedPartInput(data=request.data)
            data.is_valid(raise_exception=True)
            _no_cost_without_view_costs(data.validated_data, self.get_serializer_context())
            bom.add_printed(actor=request.user, owner=owner, **data.validated_data)
        elif kind == "component":
            data = BomLineInput(data=request.data)
            data.is_valid(raise_exception=True)
            bom.add_line(actor=request.user, owner=owner, component_id=data.validated_data["component"],
                         qty=data.validated_data["qty"], sort_order=data.validated_data.get("sort_order"))
        else:
            raise DomainError("validation_error", "Some inputs are not valid",
                              {"kind": ["Either component or printed."]}, status_code=400)
        return Response(bom_answer(owner, self.get_serializer_context()), status=201)

    @action(detail=True, methods=["patch", "delete"], url_path=r"bom/(?P<line_id>\d+)")
    def bom_line(self, request, pk=None, line_id=None):
        owner = self.get_object()
        if request.method == "DELETE":
            bom.remove_line(actor=request.user, owner=owner, line_id=int(line_id))
        else:
            data = BomLineChange(data=request.data)
            data.is_valid(raise_exception=True)
            _no_cost_without_view_costs(data.validated_data, self.get_serializer_context())
            bom.update_line(actor=request.user, owner=owner, line_id=int(line_id), **data.validated_data)
        return Response(bom_answer(owner, self.get_serializer_context()))

    @action(detail=True, methods=["post"], url_path=r"bom/(?P<line_id>\d+)/file")
    def bom_line_file(self, request, pk=None, line_id=None):
        """A printed part's sliced .3mf, step 1: a signed link to PUT the file to."""
        owner = self.get_object()
        upload_url = bom.start_part_file(actor=request.user, owner=owner, line_id=int(line_id),
                                         content_type=str(request.data.get("content_type", "")))
        return Response({"upload_url": upload_url})

    @action(detail=True, methods=["post"], url_path=r"bom/(?P<line_id>\d+)/file/confirm")
    def confirm_bom_line_file(self, request, pk=None, line_id=None):
        """Step 2: read the uploaded file's grams and minutes into the part; answers the list."""
        owner = self.get_object()
        bom.confirm_part_file(actor=request.user, owner=owner, line_id=int(line_id))
        return Response(bom_answer(owner, self.get_serializer_context()))


def components_cost_field(owner, context):
    """`components_cost` on a size's answer: the bill of materials' bought parts, only with core.view_costs."""
    return str(bom.components_cost(owner)) if can_see_costs(context) else None
