"""The bill-of-materials endpoints shared by lithophane sizes and honeycomb frames (docs/06; #318):
GET/POST `{size}/bom/`, PATCH/DELETE `{size}/bom/{line}/`. Reading needs the size's view permission, editing its
change permission; costs only with core.view_costs."""
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import MethodNotAllowed
from rest_framework.response import Response

from apps.core.permissions import can_see_costs

from . import bom


def bom_perms(app_label: str, model: str) -> dict:
    return {"bom": f"{app_label}.view_{model}", "add_bom_line": f"{app_label}.change_{model}",
            "bom_line": f"{app_label}.change_{model}"}


class BomLineInput(serializers.Serializer):
    component = serializers.IntegerField()
    qty = serializers.DecimalField(max_digits=10, decimal_places=3)
    sort_order = serializers.IntegerField(min_value=0, max_value=100000, required=False)


class BomLineChange(serializers.Serializer):
    qty = serializers.DecimalField(max_digits=10, decimal_places=3, required=False)
    sort_order = serializers.IntegerField(min_value=0, max_value=100000, required=False)


def bom_answer(owner, context) -> dict:
    costs = can_see_costs(context)
    rows = []
    loaded = list(bom.lines(owner))
    for line in loaded:
        row = {"id": line.id, "kind": line.kind, "component": line.component_id,
               "component_name": line.component.name, "unit": line.component.unit,
               "component_active": line.component.active, "qty": format(line.qty, "f"),
               "sort_order": line.sort_order}
        if costs:
            row |= {"unit_cost": str(line.component.unit_cost), "line_cost": str(bom.line_cost(line))}
        rows.append(row)
    answer = {"lines": rows}
    if costs:
        answer["components_cost"] = str(bom.components_cost(owner, loaded))
    return answer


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
        owner = self.get_object()
        data = BomLineInput(data=request.data)
        data.is_valid(raise_exception=True)
        bom.add_line(actor=request.user, owner=owner, component_id=data.validated_data["component"],
                     qty=data.validated_data["qty"], sort_order=data.validated_data.get("sort_order"))
        return Response(bom_answer(owner, self.get_serializer_context()), status=201)

    @action(detail=True, methods=["patch", "delete"], url_path=r"bom/(?P<line_id>\d+)")
    def bom_line(self, request, pk=None, line_id=None):
        owner = self.get_object()
        if request.method == "DELETE":
            bom.remove_line(actor=request.user, owner=owner, line_id=int(line_id))
        else:
            data = BomLineChange(data=request.data)
            data.is_valid(raise_exception=True)
            bom.update_line(actor=request.user, owner=owner, line_id=int(line_id), **data.validated_data)
        return Response(bom_answer(owner, self.get_serializer_context()))


def components_cost_field(owner, context):
    """`components_cost` on a size's answer: the bill of materials' bought parts, only with core.view_costs."""
    return str(bom.components_cost(owner)) if can_see_costs(context) else None
