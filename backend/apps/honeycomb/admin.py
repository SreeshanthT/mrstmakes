from django.contrib import admin

from apps.core.admin_base import ReadOnlyAdmin

from .models import FrameSize


@admin.register(FrameSize)
class FrameSizeAdmin(ReadOnlyAdmin):
    # managed in the admin panel (rules and audit in services), so read-only here
    list_display = ["name", "shape", "art_width_mm", "art_height_mm", "frame_width_mm", "active", "sort_order"]
    list_filter = ["shape", "active"]
