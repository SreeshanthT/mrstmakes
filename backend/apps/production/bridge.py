"""The printer bridge's API (docs/06 "Printer bridge"). A bridge signs in with its own token
(`Authorization: Bridge <token>`), which works here only; staff tokens do not work here."""
import hashlib
import secrets
from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.catalog.models import Printer
from apps.catalog.secrets import decrypt_code

from . import services
from .models import Bridge, PrinterLiveStatus

KEYWORD = "Bridge"
MAX_REPORTS = 50
MAX_CLOCK_AHEAD = timedelta(minutes=2)  # a report dated later than this is refused


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(30)  # 40 characters


class BridgeAuthentication(BaseAuthentication):
    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if not parts or parts[0].lower() != KEYWORD.lower().encode():
            return None
        if len(parts) != 2:
            raise AuthenticationFailed("Bad bridge token header")
        bridge = Bridge.objects.filter(token_hash=hash_token(parts[1].decode(errors="replace")), active=True).first()
        if bridge is None:
            raise AuthenticationFailed("Unknown or inactive bridge token")
        return bridge, bridge

    def authenticate_header(self, request):
        return KEYWORD


class IsBridge(BasePermission):
    def has_permission(self, request, view):
        return isinstance(request.auth, Bridge)


class BridgeView(APIView):
    authentication_classes = [BridgeAuthentication]
    permission_classes = [IsBridge]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        Bridge.objects.filter(pk=request.auth.pk).update(last_seen_at=timezone.now())


class BridgePrintersView(BridgeView):
    """The printers to connect to, with their access codes (the only place a code leaves the database)."""

    def get(self, request):
        rows = []
        for p in Printer.objects.filter(active=True, connection=Printer.Connection.BAMBU_LAN).order_by("code"):
            rows.append({"id": p.pk, "code": p.code, "model": p.model, "host": p.host, "serial_no": p.serial_no,
                         "access_code": decrypt_code(p.access_code_enc)})
        return Response(rows)


class PlateObjectSerializer(serializers.Serializer):
    id = serializers.CharField(max_length=64, allow_blank=True)
    name = serializers.CharField(max_length=255, allow_blank=True, trim_whitespace=False)


class ReportSerializer(serializers.Serializer):
    printer = serializers.IntegerField()
    state = serializers.ChoiceField(choices=PrinterLiveStatus.State.choices)
    reported_at = serializers.DateTimeField()
    job_name = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    job_file = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    progress_pct = serializers.IntegerField(min_value=0, max_value=100, required=False, allow_null=True, default=None)
    layer = serializers.IntegerField(min_value=0, required=False, allow_null=True, default=None)
    total_layers = serializers.IntegerField(min_value=0, required=False, allow_null=True, default=None)
    remaining_min = serializers.IntegerField(min_value=0, required=False, allow_null=True, default=None)
    nozzle_temp = serializers.DecimalField(max_digits=5, decimal_places=1, required=False, allow_null=True,
                                           default=None, min_value=-50, max_value=999)
    bed_temp = serializers.DecimalField(max_digits=5, decimal_places=1, required=False, allow_null=True,
                                        default=None, min_value=-50, max_value=999)
    error_code = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    estimate_minutes = serializers.IntegerField(min_value=0, required=False, allow_null=True, default=None)
    estimate_grams = serializers.DictField(child=serializers.DecimalField(max_digits=8, decimal_places=2, min_value=0),
                                           required=False, default=dict)
    # P1.8: null = the bridge has not read the sliced file yet; [] = read, no objects (or the plate is unknown)
    objects = PlateObjectSerializer(many=True, required=False, allow_null=True, default=None, max_length=500)
    skipped_objects = serializers.ListField(child=serializers.CharField(max_length=64), required=False,
                                            default=list, max_length=500)

    def validate_reported_at(self, value):
        # a report from the future would block every real report after it (newest wins)
        if value > timezone.now() + MAX_CLOCK_AHEAD:
            raise serializers.ValidationError("This report is dated in the future: check the bridge PC's clock.")
        return value


class StatusSerializer(serializers.Serializer):
    reports = ReportSerializer(many=True, allow_empty=False, max_length=MAX_REPORTS)


class BridgeStatusView(BridgeView):
    def post(self, request):
        data = StatusSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        applied = services.record_statuses(bridge=request.auth, reports=data.validated_data["reports"])
        return Response({"applied": applied})
