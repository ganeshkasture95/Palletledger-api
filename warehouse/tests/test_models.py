"""
Database-level tests for the warehouse invariants.

Every test writes with plain `objects.create()` / `.update()`, deliberately bypassing
serializers and services, to prove the DATABASE refuses illegal states on its own.
Each expected failure is wrapped in `transaction.atomic()` so the test can continue
after the IntegrityError.
"""

from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from warehouse.models import Location, Movement, Pallet, Shuttle


class GridMigrationTests(TestCase):
    """The 0002 data migration creates the fixed 5x5 floor."""

    def test_exactly_25_locations_exist(self):
        self.assertEqual(Location.objects.count(), 25)
        codes = set(Location.objects.values_list("code", flat=True))
        self.assertEqual(codes, {f"{c}{r}" for c in "ABCDE" for r in range(1, 6)})

    def test_only_a1_is_the_transfer_point(self):
        transfer = list(Location.objects.filter(kind=Location.Kind.TRANSFER).values_list("code", flat=True))
        self.assertEqual(transfer, ["A1"])
        self.assertEqual(Location.objects.filter(kind=Location.Kind.STORAGE).count(), 24)

    def test_grid_position_is_unique(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Location.objects.create(code="Z9", column="B", row=2, kind=Location.Kind.STORAGE)

    def test_column_and_row_must_be_on_the_grid(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Location.objects.create(code="F1", column="F", row=1, kind=Location.Kind.STORAGE)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Location.objects.create(code="A6", column="A", row=6, kind=Location.Kind.STORAGE)


class PalletConstraintTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tech = User.objects.create_user("tech", password="x" * 12, role=User.Role.TECHNICIAN)
        cls.c3 = Location.objects.get(code="C3")
        cls.d4 = Location.objects.get(code="D4")

    def make_pallet(self, location=None, number="P-001", barcode="BC0001", **extra):
        fields = dict(
            pallet_number=number,
            barcode=barcode,
            product_name="Basmati rice 25 kg",
            quantity=40,
            location=location or self.c3,
            loaded_by=self.tech,
        )
        fields.update(extra)
        return Pallet.objects.create(**fields)

    def unload(self, pallet):
        pallet.status = Pallet.Status.UNLOADED
        pallet.unloaded_at = timezone.now()
        pallet.unloaded_by = self.tech
        pallet.save()

    # --- one pallet per location -------------------------------------------------
    def test_second_in_stock_pallet_in_same_location_is_rejected(self):
        self.make_pallet()
        with self.assertRaises(IntegrityError) as ctx, transaction.atomic():
            self.make_pallet(number="P-002", barcode="BC0002")
        self.assertIn("location", str(ctx.exception).lower())  # names the offending column/index
        self.assertEqual(Pallet.objects.filter(location=self.c3, status=Pallet.Status.IN_STOCK).count(), 1)

    def test_location_is_reusable_after_unload(self):
        """Proves the unique index is *partial*: history rows don't block the cell."""
        first = self.make_pallet()
        self.unload(first)
        second = self.make_pallet(number="P-002", barcode="BC0002")
        self.assertEqual(second.location, self.c3)
        self.assertEqual(Pallet.objects.filter(location=self.c3).count(), 2)

    # --- unique in-stock pallet number / barcode -----------------------------------
    def test_duplicate_in_stock_pallet_number_is_rejected(self):
        self.make_pallet()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_pallet(location=self.d4, barcode="BC0002")  # same number P-001

    def test_duplicate_in_stock_barcode_is_rejected(self):
        self.make_pallet()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_pallet(location=self.d4, number="P-002")  # same barcode BC0001

    def test_pallet_number_and_barcode_reusable_after_unload(self):
        first = self.make_pallet()
        self.unload(first)
        again = self.make_pallet(location=self.d4)  # same number and barcode, physically reused pallet
        self.assertEqual(again.status, Pallet.Status.IN_STOCK)

    # --- quantity --------------------------------------------------------------------
    def test_quantity_below_one_is_rejected(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_pallet(quantity=0)

    def test_quantity_above_max_is_rejected(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_pallet(quantity=1_000_001)

    def test_quantity_boundaries_are_accepted(self):
        self.make_pallet(quantity=1)
        self.make_pallet(location=self.d4, number="P-002", barcode="BC0002", quantity=1_000_000)

    # --- status consistency ------------------------------------------------------------
    def test_unloaded_without_unloaded_at_is_rejected(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_pallet(status=Pallet.Status.UNLOADED)

    def test_in_stock_with_unloaded_at_is_rejected(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_pallet(unloaded_at=timezone.now())

    def test_unknown_status_is_rejected(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_pallet(status="LOST")

    def test_unload_before_load_is_rejected(self):
        pallet = self.make_pallet()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Pallet.objects.filter(pk=pallet.pk).update(
                status=Pallet.Status.UNLOADED,
                unloaded_at=pallet.loaded_at - timedelta(minutes=1),
                unloaded_by=self.tech,
            )

    def test_loaded_at_can_be_backdated(self):
        """default=timezone.now (not auto_now_add) lets the seed create real history."""
        past = timezone.now() - timedelta(days=5)
        pallet = self.make_pallet(loaded_at=past)
        pallet.refresh_from_db()
        self.assertEqual(pallet.loaded_at, past)

    # --- history protection ---------------------------------------------------------------
    def test_user_with_history_cannot_be_deleted(self):
        self.make_pallet()
        with self.assertRaises(ProtectedError):
            self.tech.delete()

    def test_pallet_with_movements_cannot_be_deleted(self):
        pallet = self.make_pallet()
        Movement.objects.create(type=Movement.Type.LOAD, pallet=pallet, location=self.c3, performed_by=self.tech)
        with self.assertRaises(ProtectedError):
            pallet.delete()


class MovementAndShuttleConstraintTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tech = User.objects.create_user("tech", password="x" * 12, role=User.Role.TECHNICIAN)
        cls.c3 = Location.objects.get(code="C3")
        cls.pallet = Pallet.objects.create(
            pallet_number="P-001", barcode="BC0001", product_name="Rice", quantity=1, location=cls.c3, loaded_by=cls.tech
        )

    def test_unknown_movement_type_is_rejected(self):
        # "MOVE" fits the 6-char column, so this exercises the CHECK constraint on every DB.
        # (A longer value is rejected by Postgres for its length first; SQLite ignores lengths.)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Movement.objects.create(type="MOVE", pallet=self.pallet, location=self.c3, performed_by=self.tech)

    def test_overlong_values_are_rejected_by_postgres_lengths_or_the_check(self):
        from django.db import DataError

        with self.assertRaises((IntegrityError, DataError)), transaction.atomic():
            Movement.objects.create(type="TELEPORT", pallet=self.pallet, location=self.c3, performed_by=self.tech)

    def test_battery_above_100_is_rejected(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Shuttle.objects.create(identifier="SHUTTLE-X", battery_percent=101)

    def test_battery_boundaries_are_accepted(self):
        Shuttle.objects.create(identifier="SHUTTLE-0", battery_percent=0)
        Shuttle.objects.create(identifier="SHUTTLE-100", battery_percent=100)

    def test_unknown_shuttle_status_is_rejected(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Shuttle.objects.create(identifier="SHUTTLE-X", battery_percent=50, status="FLYING")

    def test_shuttle_identifier_is_unique(self):
        Shuttle.objects.create(identifier="SHUTTLE-01", battery_percent=80)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Shuttle.objects.create(identifier="SHUTTLE-01", battery_percent=50)
