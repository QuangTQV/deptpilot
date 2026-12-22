"""The only place permission decisions are made (spec 4.3).

Permissions come from (department, role). Every module's records belong to the
module's department (HR, ACCOUNTING, MARKETING); the person who created a record
is its owner and may always act on it within their own permissions.
"""

import uuid
from dataclasses import dataclass

ALL_PERMISSIONS: frozenset[str] = frozenset(
    {
        "chat:use",
        "leave:read_own",
        "leave:create",
        "leave:cancel_own",
        "leave:approve",
        "policy:read",
        "policy:manage",
        "invoice:upload",
        "invoice:read",
        "invoice:review",
        "invoice:export",
        "limits:manage",
        "po:read",
        "po:manage",
        "receipt:create",
        "match:override",
        "draft:read",
        "draft:create",
        "draft:approve",
        "metrics:upload",
        "audit:read",
        "user:admin",
    }
)

# Granted to every active user, whatever the department.
EVERYONE: frozenset[str] = frozenset(
    {
        "chat:use",
        "leave:read_own",
        "leave:create",
        "leave:cancel_own",
        "policy:read",
        "invoice:upload",
        "invoice:read",
        "po:read",
        "receipt:create",
    }
)

# (department, role) -> extra permissions. Roles inherit nothing implicitly: listed in full.
DEPARTMENT_ROLE_PERMISSIONS: dict[tuple[str, str], frozenset[str]] = {
    ("HR", "staff"): frozenset({"leave:approve", "policy:manage"}),
    ("HR", "manager"): frozenset({"leave:approve", "policy:manage", "audit:read"}),
    ("ACCOUNTING", "staff"): frozenset({"invoice:review", "invoice:export", "po:manage"}),
    ("ACCOUNTING", "manager"): frozenset(
        {
            "invoice:review",
            "invoice:export",
            "po:manage",
            "match:override",
            "limits:manage",
            "audit:read",
        }
    ),
    ("MARKETING", "staff"): frozenset({"draft:read", "draft:create", "metrics:upload"}),
    ("MARKETING", "manager"): frozenset(
        {"draft:read", "draft:create", "draft:approve", "metrics:upload", "audit:read"}
    ),
    ("IT", "manager"): frozenset({"audit:read"}),
}


@dataclass(frozen=True)
class Principal:
    id: uuid.UUID
    department_id: uuid.UUID
    department: str
    role: str
    is_active: bool = True


@dataclass(frozen=True)
class Resource:
    type: str
    department_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None
    id: str | None = None


@dataclass(frozen=True)
class Decision:
    allow: bool
    reason: str  # stable machine-readable code


def permissions_for(department: str, role: str) -> frozenset[str]:
    if role == "admin":
        return ALL_PERMISSIONS
    return EVERYONE | DEPARTMENT_ROLE_PERMISSIONS.get((department, role), frozenset())


def authorize(user: Principal, permission: str, resource: Resource | None = None) -> Decision:
    if not user.is_active:
        return Decision(False, "inactive_user")
    if permission not in ALL_PERMISSIONS:
        return Decision(False, "unknown_permission")
    if permission not in permissions_for(user.department, user.role):
        return Decision(False, "missing_permission")
    if resource is None or user.role == "admin":
        return Decision(True, "granted")
    if resource.owner_id is not None and resource.owner_id == user.id:
        return Decision(True, "owner")
    if user.role == "employee":
        return Decision(False, "not_owner")
    if resource.department_id is None or resource.department_id != user.department_id:
        return Decision(False, "dept_mismatch")
    return Decision(True, "department")
