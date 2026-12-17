from django.contrib import admin

from .models import (
    AccessEntry,
    AppUser,
    AttendanceDay,
    AttendanceImport,
    AttendancePunch,
    FrequentDriver,
    LoginAttempt,
    Movement,
    MovementRemittance,
    Notification,
    SpreadsheetArchive,
    StaffGroup,
    StaffMember,
    Vehicle,
    VehicleAlias,
    VehicleKmAdjustment,
    WorkSite,
)


class MovementRemittanceInline(admin.TabularInline):
    model = MovementRemittance
    extra = 0


@admin.register(AppUser)
class AppUserAdmin(admin.ModelAdmin):
    list_display = ("name", "role", "requires_password", "active")
    list_filter = ("role", "requires_password", "active")
    search_fields = ("name",)


@admin.register(LoginAttempt)
class LoginAttemptAdmin(admin.ModelAdmin):
    list_display = ("created_at", "user_name", "remote_addr", "success")
    list_filter = ("success", "created_at", "user")
    search_fields = ("user_name", "remote_addr")
    readonly_fields = ("user", "user_name", "remote_addr", "success", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Vehicle)
class VehicleAdmin(admin.ModelAdmin):
    list_display = ("name", "identifier", "tracks_mileage", "uses_estimated_distance", "active", "current_km")
    list_filter = ("active", "tracks_mileage", "uses_estimated_distance")
    search_fields = ("name", "identifier")


@admin.register(FrequentDriver)
class FrequentDriverAdmin(admin.ModelAdmin):
    list_display = ("name", "active")
    list_filter = ("active",)
    search_fields = ("name",)


@admin.register(WorkSite)
class WorkSiteAdmin(admin.ModelAdmin):
    list_display = ("name", "active")
    list_filter = ("active",)
    search_fields = ("name",)


@admin.register(StaffMember)
class StaffMemberAdmin(admin.ModelAdmin):
    list_display = ("full_name", "dni", "document_number", "group", "active")
    list_filter = ("active", "group")
    search_fields = ("full_name", "dni", "document_number", "group__name")


@admin.register(StaffGroup)
class StaffGroupAdmin(admin.ModelAdmin):
    list_display = ("name", "active")
    list_filter = ("active",)
    search_fields = ("name",)


@admin.register(AttendanceImport)
class AttendanceImportAdmin(admin.ModelAdmin):
    list_display = ("original_name", "uploaded_at", "imported_by_name", "imported_punches", "duplicate_punches", "skipped_lines", "unknown_people")
    list_filter = ("uploaded_at",)
    search_fields = ("original_name", "imported_by_name", "content_hash")
    readonly_fields = ("content_hash", "total_lines", "imported_punches", "duplicate_punches", "skipped_lines", "unknown_people", "uploaded_at")


@admin.register(AttendancePunch)
class AttendancePunchAdmin(admin.ModelAdmin):
    list_display = ("punched_at", "dni", "staff_member", "punch_type", "source_import", "source_line")
    list_filter = ("punch_type", "needs_review", "device_state", "manual_type", "punched_at")
    search_fields = ("dni", "staff_member__full_name", "raw_line")


@admin.register(AttendanceDay)
class AttendanceDayAdmin(admin.ModelAdmin):
    list_display = ("work_date", "display_name", "dni", "entry_at", "exit_at", "worked_label", "status")
    list_filter = ("status", "work_date")
    search_fields = ("dni", "name_snapshot", "staff_member__full_name", "notes")


@admin.register(VehicleAlias)
class VehicleAliasAdmin(admin.ModelAdmin):
    list_display = ("alias", "vehicle", "active")
    list_filter = ("active", "vehicle")
    search_fields = ("alias", "vehicle__name", "vehicle__identifier")


@admin.register(Movement)
class MovementAdmin(admin.ModelAdmin):
    list_display = (
        "vehicle",
        "driver_name",
        "destination",
        "departure_at",
        "return_at",
        "time_is_uncertain",
        "distance_km",
        "distance_is_estimated",
        "is_deleted",
        "status_label",
    )
    list_filter = ("vehicle", "return_at", "time_is_uncertain", "distance_is_estimated", "is_deleted")
    search_fields = ("vehicle__name", "vehicle__identifier", "driver_name", "destination", "notes")
    inlines = [MovementRemittanceInline]


@admin.register(AccessEntry)
class AccessEntryAdmin(admin.ModelAdmin):
    list_display = ("entered_at", "driver_name", "vehicle_text", "created_by_name")
    list_filter = ("entered_at", "created_by_name")
    search_fields = ("driver_name", "vehicle_text", "notes")


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("created_at", "recipient", "title", "actor_name", "resolution", "read_at")
    list_filter = ("recipient", "resolution", "read_at", "created_at")
    search_fields = ("title", "message", "actor_name")


@admin.register(SpreadsheetArchive)
class SpreadsheetArchiveAdmin(admin.ModelAdmin):
    list_display = ("display_title", "period_month", "period_year", "extension", "uploaded_at")
    list_filter = ("period_year", "period_month", "extension")
    search_fields = ("title", "original_name", "notes")

# Register your models here.


@admin.register(VehicleKmAdjustment)
class VehicleKmAdjustmentAdmin(admin.ModelAdmin):
    list_display = ("vehicle", "km", "previous_km", "adjusted_at", "user_name", "note")
    list_filter = ("vehicle",)
