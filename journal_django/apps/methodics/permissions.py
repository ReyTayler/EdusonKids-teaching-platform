from rest_framework.permissions import SAFE_METHODS, BasePermission

from apps.core.permissions import IsSuperAdmin, _authenticated_with_role

READ_ROLES = ('teacher', 'manager', 'admin', 'superadmin')


class MethodicsReadAllWriteSuperadmin(BasePermission):
    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return _authenticated_with_role(request, *READ_ROLES)
        return IsSuperAdmin().has_permission(request, view)
