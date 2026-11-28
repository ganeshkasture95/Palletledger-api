from unittest import mock

from rest_framework.authtoken.models import Token
from rest_framework.test import APIRequestFactory
from rest_framework.throttling import ScopedRateThrottle

from accounts.models import User
from accounts.permissions import IsAdmin, IsAdminOrAuditor, IsAdminOrTechnician

from .helpers import PASSWORD, ApiTestCase

LOGIN = "/api/auth/login/"
LOGOUT = "/api/auth/logout/"
ME = "/api/auth/me/"


class LoginTests(ApiTestCase):
    def test_login_returns_token_and_role(self):
        res = self.client.post(LOGIN, {"username": "worker", "password": PASSWORD}, format="json")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["user"]["role"], "TECHNICIAN")
        self.assertTrue(Token.objects.filter(key=body["token"], user=self.tech).exists())
        self.tech.refresh_from_db()
        self.assertIsNotNone(self.tech.last_login)

    def test_wrong_password_unknown_user_and_inactive_user_look_identical(self):
        User.objects.create_user("gone", password=PASSWORD, role=User.Role.AUDITOR, is_active=False)
        attempts = [
            {"username": "worker", "password": "Wrong-Password-1"},
            {"username": "nobody", "password": PASSWORD},
            {"username": "gone", "password": PASSWORD},
        ]
        bodies = []
        for data in attempts:
            res = self.client.post(LOGIN, data, format="json")
            self.assertEqual(res.status_code, 400)
            bodies.append(res.json())
        self.assertEqual(bodies[0], bodies[1])
        self.assertEqual(bodies[1], bodies[2])
        self.assertEqual(bodies[0]["code"], "INVALID_CREDENTIALS")

    def test_username_is_case_and_whitespace_insensitive(self):
        res = self.client.post(LOGIN, {"username": "  WoRkEr ", "password": PASSWORD}, format="json")
        self.assertEqual(res.status_code, 200)

    def test_password_is_case_sensitive_and_not_trimmed(self):
        res = self.client.post(LOGIN, {"username": "worker", "password": f" {PASSWORD} "}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_missing_fields_give_field_errors(self):
        res = self.client.post(LOGIN, {}, format="json")
        body = self.assertErrorShape(res, "VALIDATION_ERROR")
        self.assertIn("username", body["fields"])
        self.assertIn("password", body["fields"])

    def test_stale_token_header_does_not_block_login(self):
        self.client.credentials(HTTP_AUTHORIZATION="Token not-a-real-token")
        res = self.client.post(LOGIN, {"username": "worker", "password": PASSWORD}, format="json")
        self.assertEqual(res.status_code, 200)

    def test_login_is_throttled(self):
        with mock.patch.object(ScopedRateThrottle, "THROTTLE_RATES", {"login": "3/min"}):
            for _ in range(3):
                self.client.post(LOGIN, {"username": "worker", "password": "nope-nope-nope"}, format="json")
            res = self.client.post(LOGIN, {"username": "worker", "password": PASSWORD}, format="json")
        self.assertEqual(res.status_code, 429)
        self.assertErrorShape(res, "THROTTLED")


class LogoutAndMeTests(ApiTestCase):
    def test_me_returns_current_user(self):
        self.as_user(self.auditor)
        res = self.client.get(ME)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["username"], "inspector")
        self.assertEqual(res.json()["role"], "AUDITOR")

    def test_me_requires_a_valid_token(self):
        res = self.client.get(ME)
        self.assertEqual(res.status_code, 401)
        self.assertErrorShape(res, "NOT_AUTHENTICATED")
        self.client.credentials(HTTP_AUTHORIZATION="Token garbage")
        self.assertEqual(self.client.get(ME).status_code, 401)

    def test_logout_revokes_the_token(self):
        self.as_user(self.tech)
        self.assertEqual(self.client.post(LOGOUT).status_code, 204)
        self.assertFalse(Token.objects.filter(user=self.tech).exists())
        self.assertEqual(self.client.get(ME).status_code, 401)  # same header, now dead

    def test_role_is_read_from_the_db_on_every_request(self):
        self.as_user(self.tech)
        self.assertEqual(self.client.get(ME).json()["role"], "TECHNICIAN")
        User.objects.filter(pk=self.tech.pk).update(role=User.Role.AUDITOR)
        self.assertEqual(self.client.get(ME).json()["role"], "AUDITOR")  # same token, new role


class PermissionClassTests(ApiTestCase):
    """The three card readers, checked for every role (Phase 4 endpoints rely on them)."""

    def check(self, permission, user):
        request = APIRequestFactory().get("/")
        request.user = user
        return permission().has_permission(request, view=None)

    def test_matrix(self):
        from django.contrib.auth.models import AnonymousUser

        inactive_admin = User(username="old", role=User.Role.ADMIN, is_active=False)
        expected = {
            IsAdmin: {self.admin: True, self.auditor: False, self.tech: False},
            IsAdminOrAuditor: {self.admin: True, self.auditor: True, self.tech: False},
            IsAdminOrTechnician: {self.admin: True, self.auditor: False, self.tech: True},
        }
        for permission, by_user in expected.items():
            for user, allowed in by_user.items():
                with self.subTest(permission=permission.__name__, user=user.username):
                    self.assertEqual(self.check(permission, user), allowed)
            self.assertFalse(self.check(permission, AnonymousUser()))
            self.assertFalse(self.check(permission, inactive_admin))
