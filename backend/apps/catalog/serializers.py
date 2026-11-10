from rest_framework import serializers

from .models import FilamentSpool, Printer, Product


class ProductSerializer(serializers.ModelSerializer):
    class Meta:
        model = Product
        exclude = ["deleted_at"]
        read_only_fields = ["created_at", "updated_at"]


class PrinterSerializer(serializers.ModelSerializer):
    class Meta:
        model = Printer
        fields = "__all__"
        read_only_fields = ["status", "created_at", "updated_at"]  # status changes only through batches


class FilamentSpoolSerializer(serializers.ModelSerializer):
    class Meta:
        model = FilamentSpool
        fields = "__all__"
        read_only_fields = ["grams_left", "created_at", "updated_at"]  # reduced only by batch usage

    def create(self, validated_data):
        validated_data["grams_left"] = validated_data["grams_initial"]
        return super().create(validated_data)
