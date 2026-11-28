"""
Deterministic sample history for the demo.

The history is a replay of REAL loads and unloads (Pallet + Movement rows with backdated
timestamps), not separate chart numbers. The occupancy chart is computed from those rows,
and the pallets still in stock after the last event are exactly what the map shows. So the
history and the current state are one continuous story; today's bar always equals the map.

Reproducible:
- a fixed random seed, and
- events only on the N days BEFORE today (India time), so the result does not depend on
  what time of day the seed runs. Same date -> identical data; another date -> the same
  pattern shifted to end yesterday.
"""

import random
from datetime import datetime, time, timedelta

from django.utils import timezone

from .models import Location, Movement, Pallet
from .selectors import HISTORY_TZ

RANDOM_SEED = 42
DAYS_BACK = 9
MIN_OCCUPIED, MAX_OCCUPIED = 6, 18  # hard bounds: always >= 6 free cells for new loads
DAILY_TARGET = (9, 15)  # each day drifts toward a random target, so the chart rises AND falls
FIRST_DAY_LOADS = (10, 12)
WORKDAY_MINUTES = range(8 * 60, 19 * 60)  # events between 08:00 and 19:00 IST

PRODUCTS = [
    "Basmati rice 25 kg",
    "Wheat flour 10 kg",
    "Sugar 50 kg",
    "Sunflower oil 15 L",
    "Assam tea 5 kg",
    "Toor dal 30 kg",
    "Detergent powder 20 kg",
    "Bottled water 24 x 1 L",
    "Assorted spices 10 kg",
    "Notebooks (200 pcs)",
    "Hand sanitiser 5 L",
    "LED bulbs (100 pcs)",
]


def _grid_order(code: str) -> tuple[int, str]:
    return int(code[1:]), code[0]


def generate_sample_history(*, performed_by, now=None, seed: int = RANDOM_SEED) -> dict:
    """Write the sample history into an EMPTY warehouse. Caller checks emptiness and wraps a transaction."""
    rng = random.Random(seed)
    now = now or timezone.now()
    today = timezone.localtime(now, HISTORY_TZ).date()

    locations = {loc.code: loc for loc in Location.objects.filter(kind=Location.Kind.STORAGE)}
    storage_codes = sorted(locations, key=_grid_order)
    in_stock: dict[str, Pallet] = {}  # location code -> pallet currently there
    sequence = 0
    movements = 0

    for offset in range(DAYS_BACK, 0, -1):
        day = today - timedelta(days=offset)
        occupied = len(in_stock)

        # Only pallets that were already there when the day started can leave today,
        # so every unload is strictly after its load.
        leavable = sorted(in_stock, key=_grid_order)
        if offset == DAYS_BACK:
            n_unload, n_load = 0, rng.randint(*FIRST_DAY_LOADS)
        else:
            target = rng.randint(*DAILY_TARGET)
            if occupied > target:  # busier unloading day
                n_unload, n_load = rng.randint(1, min(4, occupied - target + 1)), rng.randint(0, 2)
            else:  # busier loading day
                n_unload, n_load = rng.randint(0, 2), rng.randint(1, min(4, target - occupied + 1))
        n_unload = min(n_unload, max(0, occupied - MIN_OCCUPIED), len(leavable))
        n_load = max(0, min(n_load, MAX_OCCUPIED - (occupied - n_unload)))

        kinds = ["UNLOAD"] * n_unload + ["LOAD"] * n_load
        rng.shuffle(kinds)
        minutes = sorted(rng.sample(WORKDAY_MINUTES, len(kinds)))

        for kind, minute in zip(kinds, minutes):
            at = datetime.combine(day, time(minute // 60, minute % 60), tzinfo=HISTORY_TZ)
            if kind == "UNLOAD":
                code = rng.choice(leavable)
                leavable.remove(code)
                pallet = in_stock.pop(code)
                pallet.status = Pallet.Status.UNLOADED
                pallet.unloaded_at = at
                pallet.unloaded_by = performed_by
                pallet.save(update_fields=["status", "unloaded_at", "unloaded_by"])
                Movement.objects.create(
                    type=Movement.Type.UNLOAD, pallet=pallet, location=locations[code], performed_by=performed_by, created_at=at
                )
            else:
                free = [c for c in storage_codes if c not in in_stock]
                code = rng.choice(free)
                sequence += 1
                pallet = Pallet.objects.create(
                    pallet_number=f"P-{1000 + sequence}",
                    barcode=f"8901234{sequence:06d}",
                    product_name=rng.choice(PRODUCTS),
                    quantity=rng.randint(5, 500),
                    location=locations[code],
                    loaded_by=performed_by,
                    loaded_at=at,
                )
                Movement.objects.create(
                    type=Movement.Type.LOAD, pallet=pallet, location=locations[code], performed_by=performed_by, created_at=at
                )
                in_stock[code] = pallet
            movements += 1

    return {"pallets": sequence, "movements": movements, "in_stock": len(in_stock), "days": DAYS_BACK}
