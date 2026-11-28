"""
Stock operations: load and unload.

Two safety layers:
1. Friendly pre-checks that explain conflicts clearly (409 with a useful message).
2. The database constraints from models.py. If two requests race past the pre-checks,
   the DB rejects the second one; we map that IntegrityError to the same 409 codes,
   so a race never becomes a 500.
"""

from django.db import IntegrityError, transaction
from django.utils import timezone

from config.exceptions import DomainError

from .models import Location, Movement, Pallet

CONFLICT = 409

# Which DB rule fired? Postgres reports the constraint name; SQLite reports only
# "table.column" (e.g. "UNIQUE constraint failed: warehouse_pallet.location_id"),
# so we look for either marker.
INTEGRITY_MARKERS = (
    (("one_pallet_per_location", "warehouse_pallet.location_id"), "LOCATION_OCCUPIED",
     "{location} was just filled by someone else. Choose another location."),
    (("unique_instock_pallet_number", "warehouse_pallet.pallet_number"), "PALLET_IN_STOCK",
     "Pallet {pallet_number} was just stored by someone else."),
    (("unique_instock_barcode", "warehouse_pallet.barcode"), "BARCODE_IN_STOCK",
     "Barcode {barcode} was just stored by someone else."),
)


def get_storage_location(code: str) -> Location:
    """Resolve a location code; reject unknown codes and the transfer point A1."""
    location = Location.objects.filter(code=code).first()
    if location is None:
        raise DomainError(
            "UNKNOWN_LOCATION",
            f'"{code}" is not a location on this floor (A1-E5).',
            fields={"location": ["Unknown location."]},
        )
    if location.is_transfer_point:
        # The one invariant the DB can't hold (it needs Location.kind from another table).
        raise DomainError(
            "TRANSFER_POINT",
            f"{location.code} is the transfer point. Pallets pass through it but are never stored there.",
            fields={"location": ["Choose a storage location."]},
        )
    return location


def _check_load_conflicts(location: Location, pallet_number: str, barcode: str) -> None:
    in_stock = Pallet.objects.filter(status=Pallet.Status.IN_STOCK).select_related("location")

    occupant = in_stock.filter(location=location).first()
    if occupant:
        raise DomainError(
            "LOCATION_OCCUPIED",
            f"{location.code} already holds pallet {occupant.pallet_number}.",
            status_code=CONFLICT,
            fields={"location": ["This location is occupied."]},
        )
    same_number = in_stock.filter(pallet_number=pallet_number).first()
    if same_number:
        raise DomainError(
            "PALLET_IN_STOCK",
            f"Pallet {pallet_number} is already stored at {same_number.location.code}.",
            status_code=CONFLICT,
            fields={"pallet_number": ["This pallet is already in the warehouse."]},
        )
    same_barcode = in_stock.filter(barcode=barcode).first()
    if same_barcode:
        raise DomainError(
            "BARCODE_IN_STOCK",
            f"Barcode {barcode} is already on pallet {same_barcode.pallet_number} at {same_barcode.location.code}.",
            status_code=CONFLICT,
            fields={"barcode": ["This barcode is already in the warehouse."]},
        )


def _conflict_from_integrity_error(exc: IntegrityError, **context) -> DomainError | None:
    message = str(exc)
    for markers, code, template in INTEGRITY_MARKERS:
        if any(marker in message for marker in markers):
            return DomainError(code, template.format(**context), status_code=CONFLICT)
    return None


@transaction.atomic
def load_pallet(*, user, pallet_number: str, barcode: str, product_name: str, quantity: int, location_code: str) -> Pallet:
    """Palletize at A1, then the shuttle stores the pallet at `location_code`."""
    location = get_storage_location(location_code)
    _check_load_conflicts(location, pallet_number, barcode)

    try:
        with transaction.atomic():  # savepoint: the outer transaction survives an IntegrityError
            pallet = Pallet.objects.create(
                pallet_number=pallet_number,
                barcode=barcode,
                product_name=product_name,
                quantity=quantity,
                location=location,
                loaded_by=user,
            )
    except IntegrityError as exc:
        conflict = _conflict_from_integrity_error(
            exc, location=location.code, pallet_number=pallet_number, barcode=barcode
        )
        if conflict is None:
            raise  # an unexpected DB error is a real bug: let it surface
        raise conflict from exc

    Movement.objects.create(
        type=Movement.Type.LOAD, pallet=pallet, location=location, performed_by=user, created_at=pallet.loaded_at
    )
    return pallet


def _in_stock_pallet_at(location: Location) -> Pallet | None:
    return Pallet.objects.filter(location=location, status=Pallet.Status.IN_STOCK).first()


@transaction.atomic
def unload_pallet(*, user, location_code: str, pallet_id: int) -> Pallet:
    """The shuttle returns the pallet to A1 and it leaves warehouse stock."""
    location = get_storage_location(location_code)
    current = _in_stock_pallet_at(location)
    if current is None:
        raise DomainError("LOCATION_EMPTY", f"{location.code} is already empty.", status_code=CONFLICT)
    if current.pk != pallet_id:
        # Stale-screen guard: never unload a pallet the user didn't see.
        raise DomainError(
            "LOCATION_CHANGED",
            f"{location.code} now holds pallet {current.pallet_number}, not the one you selected. Please review.",
            status_code=CONFLICT,
        )

    # Compare-and-set: only succeeds if the pallet is STILL in stock at this instant.
    # Race-safe without row locks (SQLite has none).
    now = timezone.now()
    updated = Pallet.objects.filter(pk=current.pk, status=Pallet.Status.IN_STOCK).update(
        status=Pallet.Status.UNLOADED, unloaded_at=now, unloaded_by=user
    )
    if updated == 0:
        raise DomainError(
            "LOCATION_EMPTY", f"Pallet {current.pallet_number} was just unloaded by someone else.", status_code=CONFLICT
        )

    Movement.objects.create(
        type=Movement.Type.UNLOAD, pallet_id=current.pk, location=location, performed_by=user, created_at=now
    )
    return Pallet.objects.select_related("location", "loaded_by", "unloaded_by").get(pk=current.pk)
