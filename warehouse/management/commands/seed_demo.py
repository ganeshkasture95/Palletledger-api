"""
python manage.py seed_demo

Turns a fresh database into a ready demo. Safe to run any number of times:
- locations: recreated only if missing (they normally come from migration 0002)
- shuttle:   created once (existing values are left alone)
- users:     demo accounts from EVAL_* env vars, created or updated every run
- history:   generated only into an EMPTY warehouse (no pallets, no movements)
Nothing is ever deleted. Passwords are never printed.
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from accounts.demo import DEMO_ROLES, system_user, upsert_demo_user
from accounts.models import User
from warehouse.models import GRID_COLUMNS, GRID_ROWS, TRANSFER_POINT_CODE, Location, Movement, Pallet, Shuttle
from warehouse.sample_history import generate_sample_history

SHUTTLE_ID = "SHUTTLE-01"


def ensure_locations() -> int:
    created = 0
    for row in GRID_ROWS:
        for column in GRID_COLUMNS:
            code = f"{column}{row}"
            _, was_created = Location.objects.get_or_create(
                code=code,
                defaults={
                    "column": column,
                    "row": row,
                    "kind": Location.Kind.TRANSFER if code == TRANSFER_POINT_CODE else Location.Kind.STORAGE,
                },
            )
            created += was_created
    return created


class Command(BaseCommand):
    help = "Create/update demo accounts (from EVAL_* env vars), the shuttle and sample history. Idempotent."

    def handle(self, *args, **options):
        with transaction.atomic():
            missing_locations = ensure_locations()
            _, shuttle_created = Shuttle.objects.get_or_create(
                identifier=SHUTTLE_ID, defaults={"status": Shuttle.Status.IDLE, "battery_percent": 87}
            )
            results = [upsert_demo_user(role) for role in DEMO_ROLES]

            if Pallet.objects.exists() or Movement.objects.exists():
                history = None
            else:
                technician = next(
                    (r.user for r in results if r.role == User.Role.TECHNICIAN and r.user is not None), None
                )
                history = generate_sample_history(performed_by=technician or system_user())

        self.report(missing_locations, shuttle_created, results, history)

    def report(self, missing_locations, shuttle_created, results, history):
        out = self.stdout
        out.write(f"locations: 25 present ({missing_locations} recreated)")
        out.write(f"shuttle:   {SHUTTLE_ID} {'created' if shuttle_created else 'already present'}")
        for r in results:
            if r.action == "skipped":
                self.stderr.write(self.style.WARNING(f"users:     {r.role} skipped ({r.reason})"))
            else:
                out.write(f"users:     {r.username} ({r.role}) {r.action}")
        if history is None:
            out.write("history:   warehouse already has data, left untouched")
        else:
            out.write(
                f"history:   {history['pallets']} pallets / {history['movements']} movements over the last "
                f"{history['days']} days, {history['in_stock']} in stock now"
            )
        out.write(self.style.SUCCESS("seed_demo complete"))
