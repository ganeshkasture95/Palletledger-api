"""Production-only behaviour: Render hostname, HTTPS redirect exemption, JSON 500."""

import json
import os
import subprocess
import sys
from pathlib import Path

from django.http import HttpResponse
from django.test import Client, SimpleTestCase, override_settings
from django.urls import path

API_ROOT = Path(__file__).resolve().parent.parent


def crash(request):
    raise RuntimeError("boom")


def ok(request):
    return HttpResponse("ok")


urlpatterns = [path("crash/", crash), path("health/", ok), path("other/", ok)]
handler500 = "config.views.server_error"


def settings_in_subprocess(env_overrides: dict, expression: str):
    env = {k: v for k, v in os.environ.items() if k not in {"DATABASE_URL", "RENDER_EXTERNAL_HOSTNAME"}}
    env.update(env_overrides)
    code = (
        "import os,json,django;os.environ['DJANGO_SETTINGS_MODULE']='config.settings';django.setup();"
        f"from django.conf import settings as s;print(json.dumps({expression}))"
    )
    result = subprocess.run([sys.executable, "-c", code], cwd=API_ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


class RenderHostnameTests(SimpleTestCase):
    def test_render_hostname_is_trusted_automatically(self):
        hosts, csrf = settings_in_subprocess(
            {"RENDER_EXTERNAL_HOSTNAME": "palletledger-api.onrender.com"}, "[s.ALLOWED_HOSTS, s.CSRF_TRUSTED_ORIGINS]"
        )
        self.assertIn("palletledger-api.onrender.com", hosts)
        self.assertIn("https://palletledger-api.onrender.com", csrf)

    def test_without_render_nothing_extra_is_trusted(self):
        hosts = settings_in_subprocess({}, "s.ALLOWED_HOSTS")
        self.assertEqual(hosts, ["127.0.0.1", "localhost"])

    def test_production_mode_requires_a_secret_key(self):
        env = {k: v for k, v in os.environ.items() if k != "DJANGO_SECRET_KEY"}
        env.update({"DATABASE_URL": "postgres://u:p@localhost:5432/x", "DJANGO_SECRET_KEY": ""})
        code = "import os,django;os.environ['DJANGO_SETTINGS_MODULE']='config.settings';django.setup()"
        result = subprocess.run([sys.executable, "-c", code], cwd=API_ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DJANGO_SECRET_KEY must be set", result.stderr)


@override_settings(
    ROOT_URLCONF=__name__,
    SECURE_SSL_REDIRECT=True,
    SECURE_REDIRECT_EXEMPT=[r"^health/$"],
    SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"),
)
class HttpsRedirectTests(SimpleTestCase):
    def test_health_is_reachable_over_plain_http(self):
        self.assertEqual(Client().get("/health/").status_code, 200)

    def test_everything_else_redirects_to_https(self):
        res = Client().get("/other/")
        self.assertEqual(res.status_code, 301)
        self.assertTrue(res["Location"].startswith("https://"))

    def test_requests_already_over_https_behind_the_proxy_are_served(self):
        self.assertEqual(Client().get("/other/", HTTP_X_FORWARDED_PROTO="https").status_code, 200)


@override_settings(ROOT_URLCONF=__name__, DEBUG=False)
class JsonServerErrorTests(SimpleTestCase):
    def test_unexpected_errors_return_the_standard_json_shape(self):
        client = Client(raise_request_exception=False)
        with self.assertLogs("django.request", level="ERROR"):  # the traceback is logged for the host's logs
            res = client.get("/crash/")
        self.assertEqual(res.status_code, 500)
        self.assertEqual(res["Content-Type"], "application/json")
        self.assertEqual(res.json()["code"], "SERVER_ERROR")
        self.assertEqual(set(res.json()), {"code", "detail", "fields"})
