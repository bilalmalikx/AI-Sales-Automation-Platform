"""Permissions for the existing single-company owner/member roles.

This module is intentionally not a tenant/assignment policy implementation.
"""

from types import MappingProxyType

ROLE_PERMISSIONS = MappingProxyType(
    {
        "owner": frozenset(
            {"read", "propose", "execute", "business_write", "analytics", "admin", "export"}
        ),
        "member": frozenset({"read"}),
    }
)


def permissions_for(role):
    return ROLE_PERMISSIONS.get(role, frozenset())
