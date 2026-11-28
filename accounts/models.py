from django.contrib.auth.models import AbstractUser
from django.contrib.auth.models import UserManager as DjangoUserManager
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower


def normalize_username(username: str | None) -> str:
    """Usernames are case-insensitive: trimmed and stored lowercase."""
    return (username or "").strip().lower()


class UserManager(DjangoUserManager):
    @classmethod
    def normalize_username(cls, username):
        return normalize_username(super().normalize_username(username))

    def get_by_natural_key(self, username):
        # Used by authenticate(): makes login case-insensitive ("Demo_Admin" == "demo_admin").
        return self.get(**{self.model.USERNAME_FIELD: normalize_username(username)})


class User(AbstractUser):
    """A warehouse user. The role decides what they may do (checked on every request)."""

    class Role(models.TextChoices):
        ADMIN = "ADMIN", "Admin"
        AUDITOR = "AUDITOR", "Auditor"
        TECHNICIAN = "TECHNICIAN", "Technician"

    role = models.CharField(max_length=16, choices=Role.choices, default=Role.AUDITOR)

    objects = UserManager()

    class Meta(AbstractUser.Meta):
        constraints = [
            # Every username is stored lowercase, so the existing unique index on
            # `username` also guarantees case-insensitive uniqueness (no "Demo" + "demo").
            models.CheckConstraint(condition=Q(username=Lower("username")), name="username_is_lowercase"),
            models.CheckConstraint(
                condition=Q(role__in=["ADMIN", "AUDITOR", "TECHNICIAN"]), name="user_role_valid"
            ),
        ]

    def save(self, *args, **kwargs):
        self.username = normalize_username(self.username)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.username} ({self.role})"
