from decimal import Decimal

from rest_framework import serializers

from apps.catalog.models import FilamentSpool, Printer, Product, ProductPart
from apps.core.permissions import can_see_costs

from .models import PrintBatch, PrintRun, PrintRunLine, PrintRunSpoolUsage


class RunLineSerializer(serializers.ModelSerializer):
    part_name = serializers.CharField(source="part.name", default=None, read_only=True)

    class Meta:
        model = PrintRunLine
        fields = ["id", "part", "part_name", "implicit", "object_name", "qty_printed", "qty_skipped", "qty_good", "qty_rejected",
                  "cost", "unit_cost"]


class RunUsageSerializer(serializers.ModelSerializer):
    class Meta:
        model = PrintRunSpoolUsage
        fields = ["spool", "grams_used"]


class RunSerializer(serializers.ModelSerializer):
    """A print run (docs/05). Cost figures only with core.view_costs."""

    objects = serializers.JSONField(source="objects_on_plate", read_only=True)
    lines = RunLineSerializer(many=True, read_only=True)
    usages = RunUsageSerializer(many=True, read_only=True)

    class Meta:
        model = PrintRun
        fields = ["id", "batch", "printer", "status", "outcome", "started_at", "ended_at", "job_name", "job_file",
                  "plate", "slot_spools", "objects", "printer_report", "finished_by", "lines", "usages",
                  "wear_rate", "tariff", "filament_cost", "electricity_cost", "wear_cost"]
        read_only_fields = fields

    COST_FIELDS = ("wear_rate", "tariff", "filament_cost", "electricity_cost", "wear_cost")

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not can_see_costs(self.context):
            for name in self.COST_FIELDS:
                data.pop(name, None)
            for line in data["lines"]:
                line.pop("cost", None)
                line.pop("unit_cost", None)
        return data


class BatchSerializer(serializers.ModelSerializer):
    lithophane_units = serializers.SlugRelatedField(many=True, read_only=True, slug_field="unit_code")
    honeycomb_units = serializers.SlugRelatedField(many=True, read_only=True, slug_field="unit_code")
    runs = serializers.SerializerMethodField()
    assignments = serializers.SerializerMethodField()
    print_config = serializers.SerializerMethodField()

    class Meta:
        model = PrintBatch
        fields = [
            "id", "batch_no", "product", "qty_planned", "qty_good", "qty_rejected", "status", "started_at",
            "ended_at", "lithophane_units", "honeycomb_units", "runs", "assignments", "print_config",
        ]
        read_only_fields = [f for f in fields if f not in ("product", "qty_planned")]

    def get_print_config(self, batch):
        """How the product is printed (#335): its profiles, filament, units per plate, grams and minutes per unit, and
        5-minute links to its STL and sliced file, so production prints the right file. Null for a made-to-order
        product (each piece has its own file)."""
        from apps.core import storage

        product = batch.product
        if product.tracking_level != product.Tracking.BATCH:
            return None
        return {"process_profile": product.process_profile.name if product.process_profile_id else None,
                "filament_profile": product.filament_profile.name if product.filament_profile_id else None,
                "filament_material": product.filament_material, "filament_colour": product.filament_colour,
                "units_per_plate": product.units_per_plate, "grams_per_unit": str(product.weight_g),
                "minutes_per_unit": product.print_minutes,
                "stl_url": storage.download_url(product.stl_key) if product.stl_key else None,
                "sliced_3mf_url": storage.download_url(product.sliced_3mf_key) if product.sliced_3mf_key else None}

    def get_assignments(self, batch):
        rows = sorted(batch.assignments.all(), key=lambda a: a.printer.code)  # prefetched by the views
        return [{"printer": a.printer_id, "printer_code": a.printer.code, "slot_spools": a.slot_spools,
                 "assigned_at": a.assigned_at} for a in rows]

    def get_runs(self, batch):
        runs = sorted(batch.runs.all(), key=lambda r: r.pk)  # prefetched by the views
        return RunSerializer(runs, many=True, context=self.context).data



class BatchCreateSerializer(serializers.Serializer):
    # printed in runs on the printers assigned to it (docs/04)
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.all())
    qty_planned = serializers.IntegerField(min_value=1, required=False)  # from the units for lithophanes
    lithophane_units = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, allow_empty=False, max_length=200
    )
    honeycomb_units = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, allow_empty=False, max_length=200
    )


class SlotSpoolSerializer(serializers.Serializer):
    slot = serializers.RegexField(r"^[1-9][0-9]{0,2}$",
                                  error_messages={"invalid": "The filament number from the slicer, e.g. 1."})
    spool = serializers.PrimaryKeyRelatedField(queryset=FilamentSpool.objects.all())

    def validate_spool(self, spool):
        if spool.grams_left <= 0:
            raise serializers.ValidationError(f"Spool #{spool.pk} is empty.")
        return spool


class SpoolUsageSerializer(serializers.Serializer):
    spool_id = serializers.PrimaryKeyRelatedField(queryset=FilamentSpool.objects.all(), source="spool")
    grams_used = serializers.DecimalField(max_digits=8, decimal_places=2, min_value=Decimal("0.01"))


class BatchUnitsSerializer(serializers.Serializer):
    # units of the batch's product to add to a planned plate (#373)
    units = serializers.ListField(child=serializers.IntegerField(min_value=1), allow_empty=False, max_length=200)


class QcSerializer(serializers.Serializer):
    # a made-to-order batch (lithophane or honeycomb), unit by unit: the units that failed; the rest passed
    rejected_units = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False,
                                           max_length=200)


class RunStartSerializer(serializers.Serializer):
    printer = serializers.PrimaryKeyRelatedField(queryset=Printer.objects.all())
    started_at = serializers.DateTimeField(required=False)


class RunLineInputSerializer(serializers.Serializer):
    part = serializers.PrimaryKeyRelatedField(queryset=ProductPart.objects.all())
    qty_printed = serializers.IntegerField(min_value=0, max_value=10000)


class RunFinishSerializer(serializers.Serializer):
    ended_at = serializers.DateTimeField()
    outcome = serializers.ChoiceField(choices=["finished", "failed"], default="finished")
    spools = SpoolUsageSerializer(many=True, required=False, max_length=16)
    lines = RunLineInputSerializer(many=True, required=False, max_length=100)
    qty = serializers.IntegerField(min_value=0, max_value=10000, required=False)

    def validate_spools(self, rows):
        ids = [r["spool"].pk for r in rows]
        if len(set(ids)) != len(ids):
            raise serializers.ValidationError("Each spool can be listed once.")
        return rows


class RunQcLineSerializer(serializers.Serializer):
    line = serializers.IntegerField(min_value=1)
    qty_good = serializers.IntegerField(min_value=0, max_value=10000)
    qty_rejected = serializers.IntegerField(min_value=0, max_value=10000)


class RunQcSerializer(serializers.Serializer):
    lines = RunQcLineSerializer(many=True, required=False, max_length=100)


class ResolveSerializer(serializers.Serializer):
    parts = serializers.DictField(child=serializers.PrimaryKeyRelatedField(queryset=ProductPart.objects.all()),
                                  allow_empty=False)
    remember = serializers.BooleanField(default=True)


class CloseSerializer(serializers.Serializer):
    use_part_stock = serializers.BooleanField(default=True)
    location = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")


class AssignSerializer(serializers.Serializer):
    printer = serializers.PrimaryKeyRelatedField(queryset=Printer.objects.all())
    spools = SlotSpoolSerializer(many=True, required=False, max_length=16)

    def validate_spools(self, rows):
        slots = [r["slot"] for r in rows]
        if len(slots) != len(set(slots)):
            raise serializers.ValidationError("Each filament number can be given once.")
        return rows


# ---- slicer profiles (docs/06 "/slicer-profiles/"; #238) -------------------------------------------------------

class SlicerVersionSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    number = serializers.IntegerField()
    overrides = serializers.JSONField()
    note = serializers.CharField()
    created_by = serializers.CharField(source="created_by.username", default=None)
    created_at = serializers.DateTimeField()


class SlicerProfileSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    kind = serializers.CharField()
    base_preset = serializers.CharField()
    active = serializers.BooleanField()
    current = SlicerVersionSerializer(allow_null=True)
    updated_at = serializers.DateTimeField()


class SlicerProfileCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    kind = serializers.ChoiceField(["machine", "process", "filament"])
    base_preset = serializers.CharField(max_length=100)
    overrides = serializers.JSONField(required=False, default=dict)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class SlicerProfileEditSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100, required=False)
    active = serializers.BooleanField(required=False)
    overrides = serializers.JSONField(required=False)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class SlicerImportCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    kind = serializers.ChoiceField(["process", "filament"])
    preset = serializers.JSONField()

    def validate_preset(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("Must be the preset file's JSON object.")
        return value


class SlicerImportSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    kind = serializers.CharField()
    status = serializers.CharField()
    failure_reason = serializers.CharField()
    dropped_keys = serializers.JSONField()
    profile = serializers.IntegerField(source="profile_id", allow_null=True)
    created_at = serializers.DateTimeField()
