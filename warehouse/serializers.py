from rest_framework import serializers

from .models import MAX_PALLET_QUANTITY, Movement, Pallet, Shuttle


# --- Input ---------------------------------------------------------------------
class LocationCodeField(serializers.CharField):
    """Accepts ' c3 ' and returns 'C3'. Whether the code exists is checked by the service."""

    def __init__(self, **kwargs):
        kwargs.setdefault("max_length", 10)
        super().__init__(**kwargs)

    def to_internal_value(self, data):
        return super().to_internal_value(data).upper()


class LoadSerializer(serializers.Serializer):
    pallet_number = serializers.RegexField(
        r"^[A-Za-z0-9_-]{1,32}$",
        error_messages={"invalid": "Use 1-32 letters, numbers, dashes or underscores."},
    )
    barcode = serializers.RegexField(
        r"^[A-Za-z0-9]{4,64}$",
        error_messages={"invalid": "Use 4-64 letters and numbers only."},
    )
    product_name = serializers.CharField(max_length=120)
    quantity = serializers.IntegerField(
        min_value=1,
        max_value=MAX_PALLET_QUANTITY,
        error_messages={"invalid": "Enter a whole number."},
    )
    location = LocationCodeField()

    def validate_pallet_number(self, value):
        return value.upper()

    def validate_barcode(self, value):
        return value.upper()


class UnloadSerializer(serializers.Serializer):
    location = LocationCodeField()
    pallet_id = serializers.IntegerField(min_value=1)


# --- Output --------------------------------------------------------------------
class PalletSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Pallet
        fields = ("id", "pallet_number", "barcode", "product_name", "quantity", "loaded_at")


class PalletDetailSerializer(serializers.ModelSerializer):
    location = serializers.CharField(source="location.code")
    loaded_by = serializers.CharField(source="loaded_by.username")
    unloaded_by = serializers.CharField(source="unloaded_by.username", default=None)

    class Meta:
        model = Pallet
        fields = (
            "id", "pallet_number", "barcode", "product_name", "quantity", "status",
            "location", "loaded_at", "loaded_by", "unloaded_at", "unloaded_by",
        )


class MovementSerializer(serializers.ModelSerializer):
    pallet_id = serializers.IntegerField()
    pallet_number = serializers.CharField(source="pallet.pallet_number")
    product_name = serializers.CharField(source="pallet.product_name")
    location = serializers.CharField(source="location.code")
    performed_by = serializers.CharField(source="performed_by.username")

    class Meta:
        model = Movement
        fields = ("id", "type", "pallet_id", "pallet_number", "product_name", "location", "performed_by", "created_at")


class ShuttleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Shuttle
        fields = ("identifier", "status", "battery_percent", "updated_at")
