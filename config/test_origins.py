import os
import subprocess
import sys
from pathlib import Path

from django.test import SimpleTestCase

from config.origins import normalize_origins

API_ROOT = Path(__file__).resolve().parent.parent


class NormalizeOriginsTests(SimpleTestCase):
    def test_trailing_slash_and_path_are_removed(self):
        self.assertEqual(normalize_origins(["https://ui.example.com/"]), ["https://ui.example.com"])
        self.assertEqual(normalize_origins(["https://ui.example.com/app/login"]), ["https://ui.example.com"])

    def test_local_addresses_get_their_twin(self):
        self.assertEqual(
            normalize_origins(["http://127.0.0.1:5199/"]), ["http://127.0.0.1:5199", "http://localhost:5199"]
        )
        self.assertEqual(normalize_origins(["http://localhost:3000"]), ["http://localhost:3000", "http://127.0.0.1:3000"])

    def test_no_duplicates_and_case_insensitive_host(self):
        result = normalize_origins(["http://LOCALHOST:5173", "http://127.0.0.1:5173/", "http://localhost:5173"])
        self.assertEqual(result, ["http://localhost:5173", "http://127.0.0.1:5173"])

    def test_missing_scheme_defaults_to_http_and_garbage_is_skipped(self):
        self.assertEqual(normalize_origins(["127.0.0.1:5173"]), ["http://127.0.0.1:5173", "http://localhost:5173"])
        self.assertEqual(normalize_origins(["", "   ", "{ui_url}", "http://"]), [])


class StartupWithEvaluatorStyleOriginTests(SimpleTestCase):
    """Regression for G1: a trailing-slash {ui_url} used to fail Django's system check (corsheaders.E014)."""

    def test_system_check_passes_with_trailing_slash_origin(self):
        env = {**os.environ, "CORS_ALLOWED_ORIGINS": "http://127.0.0.1:5199/", "DJANGO_DEBUG": "0"}
        env.pop("DATABASE_URL", None)
        result = subprocess.run(
            [sys.executable, "manage.py", "check"], cwd=API_ROOT, env=env, capture_output=True, text=True, timeout=120
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("E014", result.stdout + result.stderr)
