"""
Demo accounts from the evaluator's environment variables (brief §7):

    EVAL_ADMIN_USERNAME / EVAL_ADMIN_PASSWORD
    EVAL_AUDITOR_USERNAME / EVAL_AUDITOR_PASSWORD
    EVAL_TECHNICIAN_USERNAME / EVAL_TECHNICIAN_PASSWORD

Rules: create OR update on every run; never invent a password; never print one.
"""

import os
from dataclasses import dataclass

from .models import User, normalize_username
from .services import revoke_tokens

DEMO_ROLES = (User.Role.ADMIN, User.Role.AUDITOR, User.Role.TECHNICIAN)


@dataclass
class DemoUserResult:
    role: str
    username: str | None
    action: str  # "created" | "updated" | "unchanged" | "skipped"
    user: User | None = None
    reason: str = ""


def demo_credentials(role: str) -> tuple[str | None, str | None]:
    username = os.environ.get(f"EVAL_{role}_USERNAME", "").strip() or None
    password = os.environ.get(f"EVAL_{role}_PASSWORD") or None
    return username, password


def upsert_demo_user(role: str) -> DemoUserResult:
    username, password = demo_credentials(role)
    if not username or not password:
        missing = [n for n, v in ((f"EVAL_{role}_USERNAME", username), (f"EVAL_{role}_PASSWORD", password)) if not v]
        return DemoUserResult(role, username, "skipped", reason=f"{', '.join(missing)} not set")

    username = normalize_username(username)
    user = User.objects.filter(username=username).first()
    if user is None:
        user = User(username=username)
        action = "created"
    else:
        action = "unchanged"

    # Demo users get exactly their role, are active, and never get Django admin-panel powers.
    wanted = {"role": role, "is_active": True, "is_staff": False, "is_superuser": False}
    for field, value in wanted.items():
        if getattr(user, field) != value:
            setattr(user, field, value)
            action = "updated" if action == "unchanged" else action

    # Password from the environment, NOT run through Django's strength validators:
    # the organiser's passwords must always work.
    password_changed = action == "created" or not user.check_password(password)
    if password_changed:
        user.set_password(password)
        if action == "unchanged":
            action = "updated"
    user.save()
    if password_changed and action != "created":
        revoke_tokens(user)  # a real password change ends old sessions; a re-run with the same one doesn't
    return DemoUserResult(role, username, action, user)


def system_user() -> User:
    """Non-login account that 'performed' the sample history when no demo technician is configured."""
    user, created = User.objects.get_or_create(
        username="sample-data", defaults={"role": User.Role.TECHNICIAN, "is_active": False}
    )
    if created:
        user.set_unusable_password()
        user.save(update_fields=["password"])
    return user
