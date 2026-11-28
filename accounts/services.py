"""
User-administration rules. Views stay thin; every guard lives here so it is easy to
read, test and explain.
"""

from django.db import transaction
from rest_framework.authtoken.models import Token

from config.exceptions import DomainError

from .models import User

ASSIGNABLE_ROLES = (User.Role.AUDITOR, User.Role.TECHNICIAN)


def revoke_tokens(user: User) -> None:
    """Log the user out everywhere: their next request gets 401."""
    Token.objects.filter(user=user).delete()


@transaction.atomic
def update_user(*, actor: User, target: User, role: str | None = None, is_active: bool | None = None) -> User:
    target = User.objects.select_for_update().get(pk=target.pk)
    changing_role = role is not None and role != target.role
    deactivating = is_active is False and target.is_active

    if target.pk == actor.pk and (changing_role or deactivating):
        raise DomainError(
            "SELF_ACTION_FORBIDDEN",
            "You can't change your own role or remove your own access.",
        )
    if changing_role and target.role == User.Role.ADMIN:
        raise DomainError("ADMIN_ROLE_LOCKED", "An admin's role can't be changed here.")
    if changing_role and role not in ASSIGNABLE_ROLES:
        raise DomainError("INVALID_ROLE", "Users can only be given the auditor or technician role.")
    if deactivating and target.role == User.Role.ADMIN:
        other_active_admins = User.objects.filter(role=User.Role.ADMIN, is_active=True).exclude(pk=target.pk)
        if not other_active_admins.exists():
            raise DomainError("LAST_ADMIN", "The last active admin can't be deactivated.")

    if changing_role:
        target.role = role
    if is_active is not None:
        target.is_active = is_active
    target.save(update_fields=["role", "is_active"])

    if deactivating:
        revoke_tokens(target)
    return target


@transaction.atomic
def set_user_password(*, target: User, password: str) -> None:
    """Password must already be validated. Revokes all of the user's sessions."""
    target.set_password(password)
    target.save(update_fields=["password"])
    revoke_tokens(target)
