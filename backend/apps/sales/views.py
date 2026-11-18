from rest_framework import viewsets

from apps.core.permissions import OWNER, SUPPORT

from . import services
from .models import Channel, Customer
from .serializers import ChannelSerializer, CustomerSerializer


class NoDeleteViewSet(viewsets.ModelViewSet):
    # Rows are made inactive (active=false), never deleted, so old orders keep their links.
    http_method_names = ["get", "post", "patch", "head", "options"]


class ChannelViewSet(NoDeleteViewSet):
    queryset = Channel.objects.order_by("code")
    serializer_class = ChannelSerializer
    search_fields = ["code"]
    roles_by_action = {"*": {OWNER}}

    def perform_create(self, serializer):
        serializer.instance = services.create_channel(actor=self.request.user, **serializer.validated_data)

    def perform_update(self, serializer):
        serializer.instance = services.update_channel(
            actor=self.request.user, channel_id=serializer.instance.pk, **serializer.validated_data
        )


class CustomerViewSet(NoDeleteViewSet):
    queryset = Customer.objects.order_by("name", "id")
    serializer_class = CustomerSerializer
    search_fields = ["name", "phone", "email"]
    roles_by_action = {"*": {OWNER, SUPPORT}}

    def perform_create(self, serializer):
        serializer.instance = services.create_customer(actor=self.request.user, **serializer.validated_data)

    def perform_update(self, serializer):
        serializer.instance = services.update_customer(
            actor=self.request.user, customer_id=serializer.instance.pk, **serializer.validated_data
        )
