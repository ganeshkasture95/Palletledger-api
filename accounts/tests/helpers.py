from django.core.cache import cache
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from accounts.models import User

PASSWORD = "Correct-Horse-42"


class ApiTestCase(APITestCase):
    """Shared users + helpers. Clears the throttle cache so tests never affect each other."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user("boss", password=PASSWORD, role=User.Role.ADMIN)
        cls.auditor = User.objects.create_user("inspector", password=PASSWORD, role=User.Role.AUDITOR)
        cls.tech = User.objects.create_user("worker", password=PASSWORD, role=User.Role.TECHNICIAN)

    def setUp(self):
        cache.clear()

    def token_for(self, user: User) -> str:
        return Token.objects.get_or_create(user=user)[0].key

    def as_user(self, user: User | None):
        """Authenticate the client with a real token (exercises TokenAuthentication)."""
        if user is None:
            self.client.credentials()
        else:
            self.client.credentials(HTTP_AUTHORIZATION=f"Token {self.token_for(user)}")

    def assertErrorShape(self, response, code: str | None = None):
        body = response.json()
        self.assertEqual(set(body), {"code", "detail", "fields"}, body)
        if code:
            self.assertEqual(body["code"], code, body)
        return body
