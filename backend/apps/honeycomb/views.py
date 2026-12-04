from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.permissions import crud_perms
from apps.core.viewsets import NoDeleteViewSet

from . import services
from .models import FrameSize
from .serializers import FrameSizeSerializer


class FrameSizeViewSet(NoDeleteViewSet):
    """/honeycomb/frame-sizes/: the frames the store offers (docs/06). Made inactive, never deleted."""

    queryset = FrameSize.objects.select_related("product").order_by("sort_order", "id")
    serializer_class = FrameSizeSerializer
    perms_by_action = {**crud_perms("honeycomb", "framesize"), "test_slice": "honeycomb.change_framesize"}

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
