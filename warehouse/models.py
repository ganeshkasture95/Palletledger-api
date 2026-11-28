"""
Warehouse data model.

Design rule: store each fact once, derive everything else.
- Whether a location is occupied is NOT stored; it is "is there an IN_STOCK pallet here?".
- Occupancy history is derived from pallets' loaded_at / unloaded_at.

Invariants are enforced as low as possible: by database constraints wherever the
rule can be expressed on a single table. "A1 never holds stock" needs to look at
Location.kind from another table, so it is enforced in services.py instead.
"""

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

MAX_PALLET_QUANTITY = 1_000_000
GRID_COLUMNS = "ABCDE"
GRID_ROWS = range(1, 6)
TRANSFER_POINT_CODE = "A1"


class Location(models.Model):
    """One of the 25 fixed cells on the 5x5 floor. Created by a data migration."""

    class Kind(models.TextChoices):
        TRANSFER = "TRANSFER", "Transfer point"
        STORAGE = "STORAGE", "Storage"

    code = models.CharField(max_length=2, unique=True)  # "A1".."E5"
    column = models.CharField(max_length=1)  # "A".."E"
    row = models.PositiveSmallIntegerField()  # 1..5
    kind = models.CharField(max_length=8, choices=Kind.choices)

    class Meta:
        ordering = ["row", "column"]
        constraints = [
            models.UniqueConstraint(fields=["column", "row"], name="location_unique_grid_position"),
            models.CheckConstraint(condition=Q(column__in=list(GRID_COLUMNS)), name="location_column_a_to_e"),
            models.CheckConstraint(condition=Q(row__gte=1, row__lte=5), name="location_row_1_to_5"),
            models.CheckConstraint(condition=Q(kind__in=["TRANSFER", "STORAGE"]), name="location_kind_valid"),
        ]

    def __str__(self) -> str:
        return self.code

    @property
    def is_transfer_point(self) -> bool:
        return self.kind == self.Kind.TRANSFER


class Pallet(models.Model):
    """
    A pallet that is, or once was, in the warehouse.

    Lifecycle is one-way: IN_STOCK -> UNLOADED. Unloaded pallets are kept (never
    deleted) because the audit trail and the 7-day history are computed from them.
    """

    class Status(models.TextChoices):
        IN_STOCK = "IN_STOCK", "In stock"
        UNLOADED = "UNLOADED", "Unloaded"

    pallet_number = models.CharField(max_length=32)
    barcode = models.CharField(max_length=64)
    product_name = models.CharField(max_length=120)
    quantity = models.PositiveIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(MAX_PALLET_QUANTITY)]
    )
    # Where the pallet is (IN_STOCK) or was last stored (UNLOADED).
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="pallets")
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.IN_STOCK)

    # default=timezone.now (not auto_now_add) so sample history can be backdated by the seed.
    loaded_at = models.DateTimeField(default=timezone.now, db_index=True)
    loaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="pallets_loaded"
    )
    unloaded_at = models.DateTimeField(null=True, blank=True, db_index=True)
    unloaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="pallets_unloaded",
    )

    class Meta:
        ordering = ["-loaded_at"]
        constraints = [
            # The core invariant: at most one in-stock pallet per location.
            # "Partial" (condition=...) so unloaded history rows don't block the cell forever.
            models.UniqueConstraint(
                fields=["location"], condition=Q(status="IN_STOCK"), name="one_pallet_per_location"
            ),
            models.UniqueConstraint(
                fields=["pallet_number"], condition=Q(status="IN_STOCK"), name="unique_instock_pallet_number"
            ),
            models.UniqueConstraint(
                fields=["barcode"], condition=Q(status="IN_STOCK"), name="unique_instock_barcode"
            ),
            models.CheckConstraint(
                condition=Q(quantity__gte=1, quantity__lte=MAX_PALLET_QUANTITY), name="pallet_quantity_range"
            ),
            models.CheckConstraint(condition=Q(status__in=["IN_STOCK", "UNLOADED"]), name="pallet_status_valid"),
            # Status and unload fields must agree: in stock => never unloaded; unloaded => has a time.
            models.CheckConstraint(
                condition=Q(status="IN_STOCK", unloaded_at__isnull=True, unloaded_by__isnull=True)
                | Q(status="UNLOADED", unloaded_at__isnull=False),
                name="pallet_status_consistent",
            ),
            models.CheckConstraint(
                condition=Q(unloaded_at__isnull=True) | Q(unloaded_at__gte=F("loaded_at")),
                name="pallet_unload_after_load",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.pallet_number} @ {self.location_id} ({self.status})"


class Movement(models.Model):
    """
    Append-only log of every stock change (the warehouse's diary).
    No API updates or deletes it; the Django admin shows it read-only.
    """

    class Type(models.TextChoices):
        LOAD = "LOAD", "Load"
        UNLOAD = "UNLOAD", "Unload"

    type = models.CharField(max_length=6, choices=Type.choices)
    pallet = models.ForeignKey(Pallet, on_delete=models.PROTECT, related_name="movements")
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="movements")
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="movements"
    )
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(condition=Q(type__in=["LOAD", "UNLOAD"]), name="movement_type_valid"),
        ]

    def __str__(self) -> str:
        return f"{self.type} {self.pallet_id} @ {self.location_id}"


class Shuttle(models.Model):
    """The single shuttle. Values are read from the DB; no status editing or simulation."""

    class Status(models.TextChoices):
        IDLE = "IDLE", "Idle"
        BUSY = "BUSY", "Busy"
        CHARGING = "CHARGING", "Charging"
        OFFLINE = "OFFLINE", "Offline"

    identifier = models.CharField(max_length=32, unique=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.IDLE)
    battery_percent = models.PositiveSmallIntegerField(validators=[MaxValueValidator(100)])
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(battery_percent__lte=100), name="shuttle_battery_range"),
            models.CheckConstraint(
                condition=Q(status__in=["IDLE", "BUSY", "CHARGING", "OFFLINE"]), name="shuttle_status_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.identifier} ({self.status}, {self.battery_percent}%)"
