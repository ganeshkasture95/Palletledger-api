"""
Role checks ("card readers"). `request.user` is loaded from the DB on every request by
TokenAuthentication, so a role change applies on the very next request.

Not logged in -> 401 (DRF, because TokenAuthentication sends a WWW-Authenticate header).
Logged in with the wrong role -> 403.
"""

from rest_framework.permissions import BasePermission

from .models import User


def has_role(request, *roles: str) -> bool:
    user = request.user
    return bool(user and user.is_authenticated and user.is_active and user.role in roles)


class IsAdmin(BasePermission):
    message = "Only admins can do this."

    def has_permission(self, request, view):
        return has_role(request, User.Role.ADMIN)


class IsAdminOrAuditor(BasePermission):
    message = "Only admins and auditors can view this."

    def has_permission(self, request, view):
        return has_role(request, User.Role.ADMIN, User.Role.AUDITOR)


class IsAdminOrTechnician(BasePermission):
    message = "Only admins and technicians can change stock."

    def has_permission(self, request, view):
        return has_role(request, User.Role.ADMIN, User.Role.TECHNICIAN)
