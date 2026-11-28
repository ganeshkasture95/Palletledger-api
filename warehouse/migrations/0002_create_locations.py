"""
Create the 25 fixed floor locations (A1..E5). A1 is the transfer point; the rest are storage.

The grid is part of what the schema means, not demo data, so it is created by a
migration: after `migrate` alone the warehouse exists. Idempotent (get_or_create).
"""

from django.db import migrations

COLUMNS = "ABCDE"
ROWS = range(1, 6)
TRANSFER_POINT = "A1"


def create_locations(apps, schema_editor):
    Location = apps.get_model("warehouse", "Location")
    for row in ROWS:
        for column in COLUMNS:
            code = f"{column}{row}"
            Location.objects.get_or_create(
                code=code,
                defaults={
                    "column": column,
                    "row": row,
                    "kind": "TRANSFER" if code == TRANSFER_POINT else "STORAGE",
                },
            )


def remove_locations(apps, schema_editor):
    Location = apps.get_model("warehouse", "Location")
    Location.objects.filter(code__in=[f"{c}{r}" for r in ROWS for c in COLUMNS]).delete()


class Migration(migrations.Migration):
    dependencies = [("warehouse", "0001_initial")]

    operations = [migrations.RunPython(create_locations, remove_locations)]
