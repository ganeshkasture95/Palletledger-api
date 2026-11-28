from datetime import datetime, timedelta

from warehouse.selectors import HISTORY_TZ, occupancy_history

from .helpers import DASHBOARD, MAP, WarehouseTestCase


def ist(year, month, day, hour=0, minute=0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=HISTORY_TZ)


# Fixed "now" for history tests: Fri 27 Nov 2026, 15:00 India time.
NOW = ist(2026, 11, 27, 15, 0)


def by_date(history) -> dict:
    return {h["date"]: h["occupied"] for h in history}


class DashboardEndpointTests(WarehouseTestCase):
    def test_dashboard_shape_and_today_equals_the_map(self):
        self.place("C3", "P-1")
        self.place("D4", "P-2")
        self.as_user(self.auditor)
        body = self.client.get(DASHBOARD).json()
        self.assertEqual(body["current"], {"capacity": 24, "occupied": 2, "free": 22, "occupancy_percent": 8.3})
        self.assertEqual(len(body["history"]), 7)
        self.assertEqual([h["is_today"] for h in body["history"]], [False] * 6 + [True])
        self.assertEqual(body["history"][-1]["occupied"], self.client.get(MAP).json()["summary"]["occupied"])
        self.assertTrue(all(h["occupied"] + h["free"] == 24 for h in body["history"]))
        self.assertIn("midnight", body["history_definition"])
        self.assertEqual([p["location"] for p in body["in_stock"]], ["C3", "D4"])


class OccupancyHistoryTests(WarehouseTestCase):
    def test_seven_days_oldest_first_ending_today(self):
        history = occupancy_history(now=NOW)
        self.assertEqual([h["date"] for h in history][0], "2026-11-21")
        self.assertEqual([h["date"] for h in history][-1], "2026-11-27")
        self.assertTrue(history[-1]["is_today"])

    def test_pallet_carries_forward_until_unloaded(self):
        self.place("C3", "P-1", loaded_at=ist(2026, 11, 23, 10), unloaded_at=ist(2026, 11, 25, 9))
        days = by_date(occupancy_history(now=NOW))
        self.assertEqual(days["2026-11-22"], 0)  # not loaded yet
        self.assertEqual(days["2026-11-23"], 1)  # loaded that day, still there at midnight
        self.assertEqual(days["2026-11-24"], 1)  # quiet day: state carries forward
        self.assertEqual(days["2026-11-25"], 0)  # unloaded before that day ended
        self.assertEqual(days["2026-11-27"], 0)  # today = live

    def test_india_time_day_boundary(self):
        self.place("C3", "P-1", loaded_at=ist(2026, 11, 24, 23, 59))  # late on the 24th
        self.place("D4", "P-2", loaded_at=ist(2026, 11, 25, 0, 1))  # just after midnight
        days = by_date(occupancy_history(now=NOW))
        self.assertEqual(days["2026-11-24"], 1)  # only P-1 by the end of the 24th
        self.assertEqual(days["2026-11-25"], 2)

    def test_same_day_load_and_unload_is_not_counted(self):
        self.place("C3", "P-1", loaded_at=ist(2026, 11, 24, 9), unloaded_at=ist(2026, 11, 24, 17))
        self.assertEqual(by_date(occupancy_history(now=NOW))["2026-11-24"], 0)

    def test_today_is_the_live_count_even_for_a_pallet_loaded_seconds_ago(self):
        self.place("C3", "P-1")  # loaded "now" (real clock)
        history = occupancy_history()
        self.assertEqual(history[-1]["occupied"], 1)

    def test_unloaded_exactly_at_midnight_is_gone_for_that_day(self):
        self.place("C3", "P-1", loaded_at=ist(2026, 11, 23, 10), unloaded_at=ist(2026, 11, 25, 0, 0))
        days = by_date(occupancy_history(now=NOW))
        self.assertEqual(days["2026-11-24"], 1)  # still in stock at the instant the 24th ended
        self.assertEqual(days["2026-11-25"], 0)

    def test_history_free_is_capacity_minus_occupied(self):
        for i, code in enumerate(["B1", "C1", "D1"]):
            self.place(code, f"P-{i}", loaded_at=NOW - timedelta(days=3))
        for h in occupancy_history(now=NOW):
            self.assertEqual(h["free"], 24 - h["occupied"])
