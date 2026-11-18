from rest_framework import serializers

from .models import Channel, Customer


class ChannelSerializer(serializers.ModelSerializer):
    class Meta:
        model = Channel
        fields = "__all__"
        read_only_fields = ["created_at", "updated_at"]
        extra_kwargs = {"commission_pct": {"min_value": 0, "max_value": 100}}

    # Webhooks and imports find a channel by code, so code and kind are fixed once created.
    FIXED_AFTER_CREATE = ("code", "kind")

    def validate(self, attrs):
        if self.instance is not None:
            changed = {
                f: "Cannot be changed after the channel is created"
                for f in self.FIXED_AFTER_CREATE
                if f in attrs and attrs[f] != getattr(self.instance, f)
            }
            if changed:
                raise serializers.ValidationError(changed)
        return attrs


class CustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        fields = "__all__"
        read_only_fields = ["created_at", "updated_at"]
