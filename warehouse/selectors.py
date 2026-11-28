"""
Read-side queries. Nothing here writes. Occupancy is always derived from pallet rows,
never stored, so the map, the counts and the history can't disagree.
"""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from .models import GRID_COLUMNS, GRID_ROWS, Location, Movement, Pallet

STORAGE_CAPACITY = len(GRID_COLUMNS) * len(GRID_ROWS) - 1  # 25 cells minus the transfer point = 24
HISTORY_DAYS = 7
HISTORY_TZ = ZoneInfo(settings.TIME_ZONE)  # Asia/Kolkata
HISTORY_DEFINITION = (
    "Each day's value is the number of occupied storage locations at the end of that day "
    "(midnight, India time). Today's value is the live count. Free = 24 - occupied."
)


def occupancy_summary(occupied: int) -> dict:
    return {
        "capacity": STORAGE_CAPACITY,
        "occupied": occupied,
        "free": STORAGE_CAPACITY - occupied,
        "occupancy_percent": round(occupied * 100 / STORAGE_CAPACITY, 1),
    }


def in_stock_pallets():
    return Pallet.objects.filter(status=Pallet.Status.IN_STOCK)


def warehouse_map() -> tuple[list[tuple[Location, Pallet | None]], dict]:
    """All 25 cells with their in-stock pallet. Exactly 2 queries (no N+1)."""
    locations = list(Location.objects.all())  # ordered by row, column
    pallet_by_location = {p.location_id: p for p in in_stock_pallets()}
    cells = [(loc, pallet_by_location.get(loc.id)) for loc in locations]
    return cells, occupancy_summary(len(pallet_by_location))


def occupied_at(instant: datetime) -> int:
    """How many pallets were in stock at `instant` (each pallet is an interval [loaded_at, unloaded_at))."""
    return (
        Pallet.objects.filter(loaded_at__lt=instant)
        .filter(Q(unloaded_at__isnull=True) | Q(unloaded_at__gte=instant))
        .count()
    )


def end_of_day(day: date) -> datetime:
    """The instant a day ends in India time (= midnight starting the next day)."""
    return datetime.combine(day + timedelta(days=1), time.min, tzinfo=HISTORY_TZ)


def occupancy_history(now: datetime | None = None, days: int = HISTORY_DAYS) -> list[dict]:
    """`days` entries, oldest first. Past days = state at their end; today = live."""
    now = now or timezone.now()
    today = timezone.localtime(now, HISTORY_TZ).date()
    live = in_stock_pallets().count()

    history = []
    for offset in range(days - 1, -1, -1):
        day = today - timedelta(days=offset)
        occupied = live if offset == 0 else occupied_at(end_of_day(day))
        history.append(
            {"date": day.isoformat(), "occupied": occupied, "free": STORAGE_CAPACITY - occupied, "is_today": offset == 0}
        )
    return history


def recent_movements(limit: int = 20, location: Location | None = None):
    movements = Movement.objects.select_related("pallet", "location", "performed_by")
    if location is not None:
        movements = movements.filter(location=location)  # filter BEFORE slicing
    return movements[:limit]
