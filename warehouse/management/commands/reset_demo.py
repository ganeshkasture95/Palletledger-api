"""
python manage.py reset_demo --confirm

DESTRUCTIVE, and deliberately hard to run by accident (brief §7: "clearly separate and limited
to an explicitly selected evaluation database"). Deletes all pallets and movements and the
shuttle, keeps users and locations, then runs seed_demo.

Refuses unless ALL of these hold:
1. --confirm is passed
2. not production (no DATABASE_URL)
3. SQLITE_PATH is explicitly set in the environment (never the default file)
"""

import os

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from warehouse.models import Movement, Pallet, Shuttle


class Command(BaseCommand):
    help = "DESTRUCTIVE: wipe pallets/movements/shuttle in an explicitly selected SQLite DB, then re-seed."

    def add_arguments(self, parser):
        parser.add_argument("--confirm", action="store_true", help="Required. Confirms you want to delete data.")

    def handle(self, *args, **options):
        if not options["confirm"]:
            raise CommandError("Refusing to reset without --confirm.")
        if settings.IS_PRODUCTION:
            raise CommandError("Refusing to reset: DATABASE_URL is set (production database).")
        if not os.environ.get("SQLITE_PATH"):
            raise CommandError("Refusing to reset: set SQLITE_PATH explicitly to the evaluation database file.")

        db_file = settings.DATABASES["default"]["NAME"]
        with transaction.atomic():
            movements = Movement.objects.all().delete()[0]  # movements first: they protect pallets
            pallets = Pallet.objects.all().delete()[0]
            Shuttle.objects.all().delete()
        self.stdout.write(self.style.WARNING(f"reset {db_file}: deleted {pallets} pallets, {movements} movements"))
        call_command("seed_demo", stdout=self.stdout, stderr=self.stderr)
