from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """A warehouse user. The role decides what they may do (checked on every request)."""

    class Role(models.TextChoices):
        ADMIN = "ADMIN", "Admin"
        AUDITOR = "AUDITOR", "Auditor"
        TECHNICIAN = "TECHNICIAN", "Technician"

    role = models.CharField(max_length=16, choices=Role.choices, default=Role.AUDITOR)

    def __str__(self) -> str:
        return f"{self.username} ({self.role})"
