from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from warehouse.models import Shuttle

from .helpers import DASHBOARD, MAP, MOVEMENTS, SHUTTLE, WarehouseTestCase, location_url


class MapTests(WarehouseTestCase):
    def test_map_lists_25_cells_in_grid_order_with_pallets(self):
        self.place("C3", "P-1")
        self.place("E5", "P-2")
        self.as_user(self.auditor)
        body = self.client.get(MAP).json()
        codes = [c["code"] for c in body["cells"]]
        self.assertEqual(codes[:6], ["A1", "B1", "C1", "D1", "E1", "A2"])
        self.assertEqual(len(codes), 25)
        cells = {c["code"]: c for c in body["cells"]}
        self.assertEqual(cells["A1"]["kind"], "TRANSFER")
        self.assertIsNone(cells["A1"]["pallet"])
        self.assertEqual(cells["C3"]["pallet"]["pallet_number"], "P-1")
        self.assertIsNone(cells["D4"]["pallet"])
        self.assertEqual(body["summary"], {"capacity": 24, "occupied": 2, "free": 22, "occupancy_percent": 8.3})

    def test_unloaded_pallets_are_not_on_the_map(self):
        self.place("C3", "P-1", unloaded_at=timezone.now())
        self.as_user(self.tech)
        body = self.client.get(MAP).json()
        self.assertEqual(body["summary"]["occupied"], 0)

    def test_map_uses_a_constant_number_of_queries(self):
        for i, code in enumerate(["B1", "C1", "D1", "E1", "B2", "C2", "D2", "E2"]):
            self.place(code, f"P-{i}")
        self.as_user(self.tech)
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.client.get(MAP).status_code, 200)
        # 1 token lookup + 1 locations + 1 in-stock pallets: no query per cell.
        self.assertLessEqual(len(queries), 3, [q["sql"] for q in queries])


class LocationDetailTests(WarehouseTestCase):
    def test_occupied_location_shows_full_details_and_history(self):
        pallet_id = self.api_load().json()["pallet"]["id"]
        self.as_user(self.auditor)
        body = self.client.get(location_url("c3")).json()
        self.assertEqual(body["location"]["code"], "C3")
        self.assertEqual(body["pallet"]["id"], pallet_id)
        self.assertEqual(body["pallet"]["loaded_by"], "worker")
        self.assertEqual(body["recent_movements"][0]["type"], "LOAD")

    def test_free_location_and_unknown_location(self):
        self.as_user(self.auditor)
        self.assertIsNone(self.client.get(location_url("D4")).json()["pallet"])
        res = self.client.get(location_url("Z9"))
        self.assertEqual(res.status_code, 404)
        self.assertErrorShape(res, "NOT_FOUND")


class ShuttleTests(WarehouseTestCase):
    def test_shuttle_values_come_from_the_database(self):
        Shuttle.objects.create(identifier="SHUTTLE-01", status="IDLE", battery_percent=87)
        self.as_user(self.auditor)
        body = self.client.get(SHUTTLE).json()
        self.assertEqual((body["identifier"], body["status"], body["battery_percent"]), ("SHUTTLE-01", "IDLE", 87))
        self.assertIsNone(body["last_operation_at"])
        self.api_load()
        self.assertIsNotNone(self.client.get(SHUTTLE).json()["last_operation_at"])

    def test_missing_shuttle_is_reported_clearly(self):
        self.as_user(self.tech)
        res = self.client.get(SHUTTLE)
        self.assertEqual(res.status_code, 404)
        self.assertErrorShape(res, "SHUTTLE_NOT_CONFIGURED")


class MovementListTests(WarehouseTestCase):
    def test_newest_first_and_limit_is_capped(self):
        first = self.api_load().json()["pallet"]["id"]
        self.api_unload("C3", first)
        self.as_user(self.auditor)
        rows = self.client.get(MOVEMENTS).json()
        self.assertEqual([r["type"] for r in rows], ["UNLOAD", "LOAD"])
        self.assertEqual(len(self.client.get(MOVEMENTS, {"limit": 1}).json()), 1)
        self.assertEqual(self.client.get(MOVEMENTS, {"limit": "500"}).status_code, 200)
        self.assertEqual(self.client.get(MOVEMENTS, {"limit": "nonsense"}).status_code, 200)


class ReadAccessTests(WarehouseTestCase):
    def test_reads_need_login_and_respect_roles(self):
        Shuttle.objects.create(identifier="SHUTTLE-01", battery_percent=50)
        everyone = [MAP, location_url("C3"), SHUTTLE, MOVEMENTS]
        self.as_user(None)
        for url in everyone + [DASHBOARD]:
            with self.subTest(url=url, user="anonymous"):
                self.assertEqual(self.client.get(url).status_code, 401)
        for user in (self.admin, self.auditor, self.tech):
            self.as_user(user)
            for url in everyone:
                with self.subTest(url=url, user=user.username):
                    self.assertEqual(self.client.get(url).status_code, 200)
        expected_dashboard = {self.admin: 200, self.auditor: 200, self.tech: 403}
        for user, code in expected_dashboard.items():
            self.as_user(user)
            with self.subTest(url=DASHBOARD, user=user.username):
                self.assertEqual(self.client.get(DASHBOARD).status_code, code)

    def test_old_movement_limit_edge(self):
        # backdated pallets appear in movements only if written there: reads never invent data
        self.place("C3", "P-1", loaded_at=timezone.now() - timedelta(days=2))
        self.as_user(self.tech)
        self.assertEqual(self.client.get(MOVEMENTS).json(), [])
