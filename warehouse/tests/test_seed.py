import io
import os
from contextlib import contextmanager
from datetime import datetime, time
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token

from accounts.models import User
from warehouse.models import Movement, Pallet, Shuttle
from warehouse.selectors import HISTORY_TZ, occupancy_history, warehouse_map

from .helpers import MAP, SHUTTLE, WarehouseTestCase

LOGIN = "/api/auth/login/"
ME = "/api/auth/me/"

DEMO_ENV = {
    "EVAL_ADMIN_USERNAME": "demo_admin",
    "EVAL_ADMIN_PASSWORD": "Seed-Admin-Pass-01",
    "EVAL_AUDITOR_USERNAME": "demo_auditor",
    "EVAL_AUDITOR_PASSWORD": "Seed-Audit-Pass-02",
    "EVAL_TECHNICIAN_USERNAME": "demo_technician",
    "EVAL_TECHNICIAN_PASSWORD": "Seed-Tech-Pass-003",
}


@contextmanager
def demo_env(**overrides):
    """Exactly these EVAL_* values (a local .env can't leak into the test). None = unset."""
    values = {**DEMO_ENV, **overrides}
    clean = {k: v for k, v in os.environ.items() if not k.startswith("EVAL_")}
    for key, value in values.items():
        if value is None:
            clean.pop(key, None)  # really unset (e.g. SQLITE_PATH loaded from a local .env)
        else:
            clean[key] = value
    with mock.patch.dict(os.environ, clean, clear=True):
        yield


class SeedTestCase(WarehouseTestCase):
    def seed(self, **env) -> tuple[str, str]:
        out, err = io.StringIO(), io.StringIO()
        with demo_env(**env):
            call_command("seed_demo", stdout=out, stderr=err)
        return out.getvalue(), err.getvalue()

    def login(self, username, password):
        self.client.credentials()
        return self.client.post(LOGIN, {"username": username, "password": password}, format="json")

    def snapshot(self):
        return list(
            Pallet.objects.order_by("pallet_number").values_list(
                "pallet_number", "location__code", "quantity", "product_name", "loaded_at", "unloaded_at"
            )
        )


class DemoUserSeedTests(SeedTestCase):
    def test_fresh_seed_creates_three_usable_demo_accounts(self):
        self.seed()
        for role in ("ADMIN", "AUDITOR", "TECHNICIAN"):
            username, password = DEMO_ENV[f"EVAL_{role}_USERNAME"], DEMO_ENV[f"EVAL_{role}_PASSWORD"]
            with self.subTest(role=role):
                user = User.objects.get(username=username)
                self.assertEqual(user.role, role)
                self.assertTrue(user.is_active)
                self.assertFalse(user.is_staff or user.is_superuser)  # app role != Django admin panel
                res = self.login(username, password)
                self.assertEqual(res.status_code, 200, res.json())
                self.assertEqual(res.json()["user"]["role"], role)

    def test_custom_usernames_from_the_environment(self):
        self.seed(EVAL_ADMIN_USERNAME="Boss_Local")
        self.assertEqual(User.objects.get(username="boss_local").role, "ADMIN")
        self.assertEqual(self.login("Boss_Local", DEMO_ENV["EVAL_ADMIN_PASSWORD"]).status_code, 200)

    def test_rerun_with_changed_password_updates_it_and_revokes_old_sessions(self):
        self.seed()
        tech = User.objects.get(username="demo_technician")
        old_token = Token.objects.create(user=tech).key
        out, _ = self.seed(EVAL_TECHNICIAN_PASSWORD="Rotated-Tech-Pass-9")
        self.assertIn("demo_technician (TECHNICIAN) updated", out)
        self.assertEqual(self.login("demo_technician", DEMO_ENV["EVAL_TECHNICIAN_PASSWORD"]).status_code, 400)
        self.assertEqual(self.login("demo_technician", "Rotated-Tech-Pass-9").status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {old_token}")
        self.assertEqual(self.client.get(ME).status_code, 401)

    def test_rerun_with_same_password_keeps_sessions(self):
        self.seed()
        token = Token.objects.create(user=User.objects.get(username="demo_auditor")).key
        out, _ = self.seed()
        self.assertIn("demo_auditor (AUDITOR) unchanged", out)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
        self.assertEqual(self.client.get(ME).status_code, 200)

    def test_missing_variables_skip_that_role_with_a_warning(self):
        out, err = self.seed(EVAL_AUDITOR_PASSWORD=None)
        self.assertIn("AUDITOR skipped", err)
        self.assertIn("EVAL_AUDITOR_PASSWORD", err)
        self.assertFalse(User.objects.filter(username="demo_auditor").exists())  # no invented password
        self.assertTrue(User.objects.filter(username="demo_admin").exists())
        self.assertIn("seed_demo complete", out)

    def test_demo_user_is_repaired_if_deactivated_or_role_changed(self):
        self.seed()
        User.objects.filter(username="demo_technician").update(is_active=False, role="AUDITOR", is_staff=True)
        self.seed()
        tech = User.objects.get(username="demo_technician")
        self.assertEqual((tech.is_active, tech.role, tech.is_staff), (True, "TECHNICIAN", False))

    def test_passwords_never_appear_in_the_output(self):
        out, err = self.seed()
        out2, err2 = self.seed(EVAL_ADMIN_PASSWORD="Another-Admin-Pass-7")
        for text in (out, err, out2, err2):
            for secret in (*[v for k, v in DEMO_ENV.items() if k.endswith("PASSWORD")], "Another-Admin-Pass-7"):
                self.assertNotIn(secret, text)


class IdempotenceTests(SeedTestCase):
    def test_running_twice_changes_nothing(self):
        self.seed()
        counts = (User.objects.count(), Pallet.objects.count(), Movement.objects.count(), Shuttle.objects.count())
        snapshot = self.snapshot()
        out, _ = self.seed()
        self.assertEqual(
            counts, (User.objects.count(), Pallet.objects.count(), Movement.objects.count(), Shuttle.objects.count())
        )
        self.assertEqual(snapshot, self.snapshot())
        self.assertIn("left untouched", out)

    def test_non_demo_data_survives(self):
        self.seed()
        Shuttle.objects.update(battery_percent=42, status="CHARGING")
        self.seed()
        self.assertTrue(User.objects.filter(username="boss").exists())  # created by the test base class
        self.assertEqual(Shuttle.objects.get().battery_percent, 42)

    def test_existing_stock_is_never_replaced_by_sample_history(self):
        self.place("C3", "REAL-1")
        out, _ = self.seed()
        self.assertEqual(list(Pallet.objects.values_list("pallet_number", flat=True)), ["REAL-1"])
        self.assertEqual(Movement.objects.count(), 0)
        self.assertIn("left untouched", out)


# reset_demo is (by design) refused in production mode. These tests describe the local/evaluation
# environment, so they state that explicitly; otherwise they fail when the suite runs on Postgres.
@override_settings(IS_PRODUCTION=False)
class SampleHistoryTests(SeedTestCase):
    def test_history_is_consistent_and_entirely_in_the_past(self):
        self.seed()
        start_of_today = datetime.combine(timezone.localtime(timezone.now(), HISTORY_TZ).date(), time.min, tzinfo=HISTORY_TZ)
        self.assertGreater(Pallet.objects.count(), 10)
        for pallet in Pallet.objects.all():
            moves = {m.type: m for m in pallet.movements.all()}
            self.assertEqual(moves["LOAD"].created_at, pallet.loaded_at)
            self.assertLess(pallet.loaded_at, start_of_today)
            if pallet.status == "UNLOADED":
                self.assertEqual(moves["UNLOAD"].created_at, pallet.unloaded_at)
                self.assertLess(pallet.loaded_at, pallet.unloaded_at)
                self.assertLess(pallet.unloaded_at, start_of_today)
            else:
                self.assertNotIn("UNLOAD", moves)

    def test_end_state_leaves_room_and_today_equals_the_map(self):
        self.seed()
        _, summary = warehouse_map()
        self.assertTrue(6 <= summary["occupied"] <= 18, summary)
        self.assertGreaterEqual(summary["free"], 6)
        self.assertEqual(occupancy_history()[-1]["occupied"], summary["occupied"])
        self.as_user(self.auditor)
        self.assertEqual(self.client.get(MAP).json()["summary"], summary)

    def test_chart_has_shape_and_sane_values(self):
        self.seed()
        values = [h["occupied"] for h in occupancy_history()]
        self.assertTrue(all(0 <= v <= 24 for v in values))
        self.assertGreater(len(set(values)), 1, "flat chart: the sample history should rise and fall")

    def test_history_is_reproducible(self):
        self.seed()
        first = self.snapshot()
        with demo_env(SQLITE_PATH="explicit-test-db.sqlite3"):
            call_command("reset_demo", confirm=True, stdout=io.StringIO(), stderr=io.StringIO())
        self.assertEqual(first, self.snapshot())

    def test_history_attributed_to_demo_technician_or_system_account(self):
        self.seed()
        self.assertEqual(set(Movement.objects.values_list("performed_by__username", flat=True)), {"demo_technician"})

    def test_without_a_technician_the_system_account_is_used_and_cannot_log_in(self):
        self.seed(EVAL_TECHNICIAN_USERNAME=None, EVAL_TECHNICIAN_PASSWORD=None)
        system = User.objects.get(username="sample-data")
        self.assertFalse(system.is_active)
        self.assertFalse(system.has_usable_password())
        self.assertEqual(set(Movement.objects.values_list("performed_by", flat=True)), {system.pk})


class ShuttleSeedTests(SeedTestCase):
    def test_fresh_seed_makes_the_shuttle_page_work(self):
        self.seed()
        self.as_user(self.tech)
        res = self.client.get(SHUTTLE)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["identifier"], "SHUTTLE-01")
        self.assertIsNotNone(res.json()["last_operation_at"])


@override_settings(IS_PRODUCTION=False)
class ResetDemoTests(SeedTestCase):
    def reset(self, **env):
        with demo_env(**env):
            call_command("reset_demo", confirm=True, stdout=io.StringIO(), stderr=io.StringIO())

    def test_refuses_without_confirm(self):
        with demo_env(SQLITE_PATH="explicit.sqlite3"), self.assertRaisesMessage(CommandError, "--confirm"):
            call_command("reset_demo", stdout=io.StringIO())

    def test_refuses_without_explicit_sqlite_path(self):
        with demo_env(SQLITE_PATH=None), self.assertRaisesMessage(CommandError, "SQLITE_PATH"):
            call_command("reset_demo", confirm=True, stdout=io.StringIO())

    def test_refuses_in_production(self):
        with self.settings(IS_PRODUCTION=True), self.assertRaisesMessage(CommandError, "production"):
            self.reset(SQLITE_PATH="explicit.sqlite3")

    def test_reset_wipes_stock_only_and_reseeds(self):
        self.seed()
        cells, _ = warehouse_map()
        free_code = next(loc.code for loc, pallet in cells if pallet is None and loc.kind == "STORAGE")
        self.place(free_code, "REAL-1")
        self.reset(SQLITE_PATH="explicit.sqlite3")
        self.assertFalse(Pallet.objects.filter(pallet_number="REAL-1").exists())
        self.assertTrue(User.objects.filter(username="boss").exists())  # users kept
        self.assertTrue(Pallet.objects.filter(pallet_number="P-1001").exists())  # re-seeded
        self.assertEqual(Shuttle.objects.count(), 1)
