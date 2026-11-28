from datetime import timedelta

from django.utils import timezone

from accounts.tests.helpers import ApiTestCase
from warehouse.models import Location, Movement, Pallet

LOAD = "/api/operations/load/"
UNLOAD = "/api/operations/unload/"
MAP = "/api/warehouse/"
DASHBOARD = "/api/dashboard/"
SHUTTLE = "/api/shuttle/"
MOVEMENTS = "/api/movements/"


def location_url(code: str) -> str:
    return f"/api/locations/{code}/"


class WarehouseTestCase(ApiTestCase):
    def load_payload(self, **overrides) -> dict:
        payload = {
            "pallet_number": "P-001",
            "barcode": "8901234567890",
            "product_name": "Basmati rice 25 kg",
            "quantity": 40,
            "location": "C3",
        }
        payload.update(overrides)
        return payload

    def api_load(self, user=None, **overrides):
        self.as_user(user or self.tech)
        return self.client.post(LOAD, self.load_payload(**overrides), format="json")

    def api_unload(self, location, pallet_id, user=None):
        self.as_user(user or self.tech)
        return self.client.post(UNLOAD, {"location": location, "pallet_id": pallet_id}, format="json")

    def place(self, code: str, number: str, barcode: str | None = None, loaded_at=None, unloaded_at=None) -> Pallet:
        """Put a pallet straight into the DB (for read-side tests)."""
        if loaded_at is None:
            # If an unload time is given, load an hour before it. Otherwise "now" could land a few
            # microseconds AFTER the unload time and (rightly) violate pallet_unload_after_load.
            loaded_at = unloaded_at - timedelta(hours=1) if unloaded_at is not None else timezone.now()
        pallet = Pallet.objects.create(
            pallet_number=number,
            barcode=barcode or f"BC{number.replace('-', '')}",
            product_name=f"Product {number}",
            quantity=10,
            location=Location.objects.get(code=code),
            loaded_by=self.tech,
            loaded_at=loaded_at,
        )
        if unloaded_at is not None:
            Pallet.objects.filter(pk=pallet.pk).update(
                status=Pallet.Status.UNLOADED, unloaded_at=unloaded_at, unloaded_by=self.tech
            )
            pallet.refresh_from_db()
        return pallet

    def counts(self) -> tuple[int, int]:
        return Pallet.objects.count(), Movement.objects.count()
