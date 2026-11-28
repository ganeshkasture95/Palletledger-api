from django.contrib import admin

from .models import Location, Movement, Pallet, Shuttle


@admin.register(Location)
class LocationAdmin(admin.ModelAdmin):
    list_display = ("code", "column", "row", "kind")
    list_filter = ("kind",)
    ordering = ("row", "column")

    # The 25 cells are fixed by a migration; they are not added or removed by hand.
    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Pallet)
class PalletAdmin(admin.ModelAdmin):
    list_display = ("pallet_number", "barcode", "product_name", "quantity", "location", "status", "loaded_at", "unloaded_at")
    list_filter = ("status", "location")
    search_fields = ("pallet_number", "barcode", "product_name")


@admin.register(Movement)
class MovementAdmin(admin.ModelAdmin):
    """Read-only: the movement log is append-only."""

    list_display = ("created_at", "type", "pallet", "location", "performed_by")
    list_filter = ("type",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Shuttle)
class ShuttleAdmin(admin.ModelAdmin):
    list_display = ("identifier", "status", "battery_percent", "updated_at")
