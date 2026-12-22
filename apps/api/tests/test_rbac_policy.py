"""Permission matrix snapshot and deny-by-default (spec 4.3, M1 acceptance)."""

import uuid

import pytest

from app.rbac.policy import (
    ALL_PERMISSIONS,
    DEPARTMENT_ROLE_PERMISSIONS,
    Principal,
    Resource,
    authorize,
    permissions_for,
)

DEPARTMENTS = ["HR", "ACCOUNTING", "MARKETING", "IT"]
ROLES = ["employee", "staff", "manager", "admin"]
BASE = [
    "chat:use",
    "invoice:read",
    "invoice:upload",
    "leave:cancel_own",
    "leave:create",
    "leave:read_own",
    "po:read",
    "policy:read",
    "receipt:create",
]

# Changing who can do what must change this snapshot on purpose.
EXPECTED = {
    ("HR", "employee"): BASE,
    ("HR", "staff"): sorted([*BASE, "leave:approve", "policy:manage"]),
    ("HR", "manager"): sorted([*BASE, "leave:approve", "policy:manage", "audit:read"]),
    ("ACCOUNTING", "employee"): BASE,
    ("ACCOUNTING", "staff"): sorted([*BASE, "invoice:review", "invoice:export", "po:manage"]),
    ("ACCOUNTING", "manager"): sorted(
        [
            *BASE,
            "invoice:review",
            "invoice:export",
            "po:manage",
            "match:override",
            "limits:manage",
            "audit:read",
        ]
    ),
    ("MARKETING", "employee"): BASE,
    ("MARKETING", "staff"): sorted([*BASE, "draft:read", "draft:create", "metrics:upload"]),
    ("MARKETING", "manager"): sorted(
        [*BASE, "draft:read", "draft:create", "draft:approve", "metrics:upload", "audit:read"]
    ),
    ("IT", "employee"): BASE,
    ("IT", "staff"): BASE,
    ("IT", "manager"): sorted([*BASE, "audit:read"]),
}


@pytest.mark.parametrize("dept", DEPARTMENTS)
@pytest.mark.parametrize("role", ROLES)
def test_permission_matrix_snapshot(dept: str, role: str) -> None:
    expected = sorted(ALL_PERMISSIONS) if role == "admin" else EXPECTED[(dept, role)]
    assert sorted(permissions_for(dept, role)) == expected


def test_every_granted_permission_is_known() -> None:
    for perms in DEPARTMENT_ROLE_PERMISSIONS.values():
        assert perms <= ALL_PERMISSIONS


def _p(dept: str = "HR", role: str = "employee", active: bool = True) -> Principal:
    return Principal(uuid.uuid4(), uuid.uuid4(), dept, role, active)


def test_deny_by_default_for_unknown_permissions_and_inactive_users() -> None:
    assert authorize(_p(role="admin"), "anything:else").reason == "unknown_permission"
    assert authorize(_p(active=False), "chat:use").reason == "inactive_user"
    assert authorize(_p(), "leave:approve").reason == "missing_permission"


def test_employees_reach_only_their_own_records() -> None:
    me = _p()
    own = Resource("leave", department_id=uuid.uuid4(), owner_id=me.id)
    other = Resource("leave", department_id=me.department_id, owner_id=uuid.uuid4())
    assert authorize(me, "leave:read_own", own).allow
    assert authorize(me, "leave:read_own", other).reason == "not_owner"


def test_staff_reach_only_their_department() -> None:
    hr = _p("HR", "staff")
    same = Resource("leave", department_id=hr.department_id, owner_id=uuid.uuid4())
    other = Resource("leave", department_id=uuid.uuid4(), owner_id=uuid.uuid4())
    assert authorize(hr, "leave:approve", same).reason == "department"
    assert authorize(hr, "leave:approve", other).reason == "dept_mismatch"


def test_admin_crosses_departments() -> None:
    other = Resource("invoice", department_id=uuid.uuid4(), owner_id=uuid.uuid4())
    assert authorize(_p("IT", "admin"), "invoice:review", other).allow
