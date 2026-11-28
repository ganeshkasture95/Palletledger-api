from django.db import IntegrityError, transaction
from rest_framework.authtoken.models import Token

from accounts.models import User

from .helpers import PASSWORD, ApiTestCase

USERS = "/api/users/"
LOGIN = "/api/auth/login/"
ME = "/api/auth/me/"


def user_url(user: User) -> str:
    return f"{USERS}{user.pk}/"


class UserEndpointAccessTests(ApiTestCase):
    def test_only_admins_can_manage_users(self):
        cases = [(None, 401), (self.auditor, 403), (self.tech, 403), (self.admin, 200)]
        for user, expected in cases:
            with self.subTest(user=getattr(user, "username", "anonymous")):
                self.as_user(user)
                self.assertEqual(self.client.get(USERS).status_code, expected)
                if expected != 200:
                    create = self.client.post(USERS, {"username": "x1x", "role": "AUDITOR", "password": PASSWORD})
                    self.assertEqual(create.status_code, expected)
                    self.assertEqual(self.client.patch(user_url(self.tech), {"is_active": False}).status_code, expected)
        self.assertFalse(User.objects.filter(username="x1x").exists())
        self.tech.refresh_from_db()
        self.assertTrue(self.tech.is_active)

    def test_forbidden_errors_use_the_standard_shape(self):
        self.as_user(self.auditor)
        self.assertErrorShape(self.client.get(USERS), "PERMISSION_DENIED")

    def test_delete_is_not_offered(self):
        self.as_user(self.admin)
        res = self.client.delete(user_url(self.tech))
        self.assertEqual(res.status_code, 405)
        self.assertErrorShape(res, "METHOD_NOT_ALLOWED")
        self.assertTrue(User.objects.filter(pk=self.tech.pk).exists())

    def test_list_includes_inactive_users_and_hides_passwords(self):
        User.objects.create_user("gone", password=PASSWORD, role=User.Role.AUDITOR, is_active=False)
        self.as_user(self.admin)
        rows = self.client.get(USERS).json()
        self.assertIn("gone", [r["username"] for r in rows])
        self.assertTrue(all("password" not in r for r in rows))


class CreateUserTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.as_user(self.admin)

    def test_create_technician_who_can_then_log_in(self):
        res = self.client.post(USERS, {"username": "Ravi_Tech", "role": "TECHNICIAN", "password": PASSWORD}, format="json")
        self.assertEqual(res.status_code, 201, res.json())
        self.assertEqual(res.json()["username"], "ravi_tech")  # stored lowercase
        self.client.credentials()
        login = self.client.post(LOGIN, {"username": "ravi_tech", "password": PASSWORD}, format="json")
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.json()["user"]["role"], "TECHNICIAN")

    def test_admin_role_cannot_be_assigned(self):
        res = self.client.post(USERS, {"username": "newboss", "role": "ADMIN", "password": PASSWORD}, format="json")
        body = self.assertErrorShape(res, "VALIDATION_ERROR")
        self.assertIn("role", body["fields"])

    def test_duplicate_username_in_another_case_is_rejected(self):
        res = self.client.post(USERS, {"username": "WORKER", "role": "AUDITOR", "password": PASSWORD}, format="json")
        self.assertEqual(res.status_code, 400)
        body = self.assertErrorShape(res, "USERNAME_TAKEN")
        self.assertIn("username", body["fields"])

    def test_invalid_usernames(self):
        for bad in ["ab", "has space", "semi;colon", "x" * 31, ""]:
            with self.subTest(username=bad):
                res = self.client.post(USERS, {"username": bad, "role": "AUDITOR", "password": PASSWORD}, format="json")
                self.assertIn("username", self.assertErrorShape(res, "VALIDATION_ERROR")["fields"])

    def test_password_policy(self):
        bad_passwords = {
            "too short (11)": "Abcdefgh-1x",
            "too long (129)": "Ab1-" + "x" * 125,
            "contains a space": "Correct Horse 42",
            "too common": "password1234",
            "all digits": "123456789012",
            "too similar to username": "maintenanceguy",
        }
        for label, pw in bad_passwords.items():
            with self.subTest(label):
                res = self.client.post(
                    USERS, {"username": "maintenanceguy", "role": "AUDITOR", "password": pw}, format="json"
                )
                self.assertIn("password", self.assertErrorShape(res, "VALIDATION_ERROR")["fields"])
        self.assertFalse(User.objects.filter(username="maintenanceguy").exists())

    def test_boundary_passwords_are_accepted(self):
        for i, pw in enumerate(["Abcdefgh-12x", "Ab1-" + "x" * 124]):  # 12 and 128 characters
            with self.subTest(length=len(pw)):
                res = self.client.post(USERS, {"username": f"edge{i}", "role": "AUDITOR", "password": pw}, format="json")
                self.assertEqual(res.status_code, 201, res.json())


class UpdateUserTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.as_user(self.admin)

    def test_change_role_applies_to_the_users_next_request(self):
        tech_token = self.token_for(self.tech)
        res = self.client.patch(user_url(self.tech), {"role": "AUDITOR"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["role"], "AUDITOR")
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {tech_token}")
        self.assertEqual(self.client.get(ME).json()["role"], "AUDITOR")

    def test_cannot_change_own_role_or_deactivate_self(self):
        for change in ({"role": "AUDITOR"}, {"is_active": False}):
            with self.subTest(change=change):
                res = self.client.patch(user_url(self.admin), change, format="json")
                self.assertErrorShape(res, "SELF_ACTION_FORBIDDEN")
        self.admin.refresh_from_db()
        self.assertEqual((self.admin.role, self.admin.is_active), ("ADMIN", True))

    def test_admin_role_is_locked(self):
        other_admin = User.objects.create_user("boss2", password=PASSWORD, role=User.Role.ADMIN)
        res = self.client.patch(user_url(other_admin), {"role": "TECHNICIAN"}, format="json")
        self.assertErrorShape(res, "ADMIN_ROLE_LOCKED")

    def test_cannot_promote_to_admin(self):
        res = self.client.patch(user_url(self.tech), {"role": "ADMIN"}, format="json")
        self.assertErrorShape(res, "INVALID_ROLE")

    def test_last_active_admin_is_protected(self):
        """Self-guard normally covers this; test the service guard directly via a second admin."""
        from accounts import services
        from config.exceptions import DomainError

        other_admin = User.objects.create_user("boss2", password=PASSWORD, role=User.Role.ADMIN)
        User.objects.filter(pk=self.admin.pk).update(is_active=False)  # boss2 is now the only active admin
        with self.assertRaises(DomainError) as ctx:
            services.update_user(actor=self.admin, target=other_admin, is_active=False)
        self.assertEqual(ctx.exception.error_code, "LAST_ADMIN")

    def test_deactivate_revokes_access_immediately_and_reactivate_restores_it(self):
        tech_token = self.token_for(self.tech)
        res = self.client.patch(user_url(self.tech), {"is_active": False}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertFalse(Token.objects.filter(user=self.tech).exists())

        self.client.credentials(HTTP_AUTHORIZATION=f"Token {tech_token}")
        self.assertEqual(self.client.get(ME).status_code, 401)  # bounced on next request
        self.client.credentials()
        self.assertEqual(
            self.client.post(LOGIN, {"username": "worker", "password": PASSWORD}, format="json").json()["code"],
            "INVALID_CREDENTIALS",
        )

        self.as_user(self.admin)
        self.client.patch(user_url(self.tech), {"is_active": True}, format="json")
        self.client.credentials()
        self.assertEqual(self.client.post(LOGIN, {"username": "worker", "password": PASSWORD}, format="json").status_code, 200)

    def test_empty_patch_is_rejected(self):
        self.assertErrorShape(self.client.patch(user_url(self.tech), {}, format="json"), "VALIDATION_ERROR")


class SetPasswordTests(ApiTestCase):
    def test_reset_password_revokes_old_sessions(self):
        old_token = self.token_for(self.tech)
        self.as_user(self.admin)
        res = self.client.post(f"{user_url(self.tech)}set-password/", {"password": "Brand-New-Pass-77"}, format="json")
        self.assertEqual(res.status_code, 204)

        self.client.credentials(HTTP_AUTHORIZATION=f"Token {old_token}")
        self.assertEqual(self.client.get(ME).status_code, 401)
        self.client.credentials()
        self.assertEqual(self.client.post(LOGIN, {"username": "worker", "password": PASSWORD}, format="json").status_code, 400)
        self.assertEqual(
            self.client.post(LOGIN, {"username": "worker", "password": "Brand-New-Pass-77"}, format="json").status_code, 200
        )

    def test_reset_password_enforces_policy(self):
        self.as_user(self.admin)
        res = self.client.post(f"{user_url(self.tech)}set-password/", {"password": "short"}, format="json")
        self.assertIn("password", self.assertErrorShape(res, "VALIDATION_ERROR")["fields"])

    def test_non_admin_cannot_reset_passwords(self):
        self.as_user(self.tech)
        res = self.client.post(f"{user_url(self.auditor)}set-password/", {"password": "Brand-New-Pass-77"}, format="json")
        self.assertEqual(res.status_code, 403)


class UsernameDatabaseRuleTests(ApiTestCase):
    def test_usernames_are_normalised_on_save(self):
        user = User.objects.create_user("  MixedCase ", password=PASSWORD)
        self.assertEqual(user.username, "mixedcase")

    def test_database_rejects_uppercase_usernames_written_directly(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.filter(pk=self.tech.pk).update(username="WORKER")

    def test_database_rejects_unknown_roles(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.filter(pk=self.tech.pk).update(role="SUPERUSER")
