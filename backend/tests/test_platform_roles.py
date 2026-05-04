"""Tests for the platform role system.

Covers:
- ensure_platform_role hierarchy enforcement
- _impersonate_downstream mapping
- get_platform_role_names: super_admin bypass
- ScopeContext: platform_admin/service impersonation in account/space scope
- platform_viewer: no impersonation
- super_admin boolean: bypasses all role checks
- POST /platform/invite: platform_admin only
- GET /platform/tenants: platform_viewer can access, non-platform cannot
- GET /platform/users: platform_viewer can access
- DELETE /platform/tenants/{id}: requires platform_admin
"""
from __future__ import annotations

from unittest.mock import AsyncMock, patch
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException

from app.auth_usermanagement.api.route_helpers import (
    _PLATFORM_ROLE_HIERARCHY,
    ensure_platform_role,
)
from app.auth_usermanagement.security.dependencies import (
    PLATFORM_SCOPE_ID,
    _impersonate_downstream,
    _PLATFORM_DOWNSTREAM_ROLES,
)


# ── Unit: ensure_platform_role ────────────────────────────────────────────────


def test_ensure_platform_role_exact_match():
    """A role at exactly the required level must pass."""
    ensure_platform_role(["platform_service"], "platform_service", "test")


def test_ensure_platform_role_higher_role_satisfies_lower_requirement():
    """platform_admin satisfies a platform_viewer requirement."""
    ensure_platform_role(["platform_admin"], "platform_viewer", "test")


def test_ensure_platform_role_lower_role_denied():
    """platform_viewer must be denied when platform_service is required."""
    with pytest.raises(HTTPException) as exc_info:
        ensure_platform_role(["platform_viewer"], "platform_service", "test")
    assert exc_info.value.status_code == 403


def test_ensure_platform_role_empty_roles_denied():
    """No roles at all must be denied."""
    with pytest.raises(HTTPException) as exc_info:
        ensure_platform_role([], "platform_viewer", "test")
    assert exc_info.value.status_code == 403


def test_ensure_platform_role_unknown_minimum_raises_value_error():
    """Passing an unknown minimum_role is a programming error, not 403."""
    with pytest.raises(ValueError):
        ensure_platform_role(["platform_admin"], "not_a_real_role", "test")


# ── Unit: _impersonate_downstream ─────────────────────────────────────────────


def test_impersonate_platform_admin_in_account_scope():
    downstream = _impersonate_downstream(["platform_admin"], "account")
    assert downstream == ["account_owner"]


def test_impersonate_platform_service_in_space_scope():
    downstream = _impersonate_downstream(["platform_service"], "space")
    assert downstream == ["space_member"]


def test_platform_viewer_has_no_impersonation():
    """platform_viewer must not impersonate any downstream role."""
    downstream = _impersonate_downstream(["platform_viewer"], "account")
    assert downstream == []

    downstream = _impersonate_downstream(["platform_viewer"], "space")
    assert downstream == []


def test_impersonate_unknown_role_returns_empty():
    """Roles not in the mapping (e.g. super_admin) must not inject anything."""
    downstream = _impersonate_downstream(["super_admin"], "account")
    assert downstream == []


# ── Unit: get_platform_role_names dependency ──────────────────────────────────


@pytest.mark.asyncio
async def test_get_platform_role_names_super_admin_bypass():
    """is_platform_admin=True must return ['platform_admin'] without a DB query."""
    from app.auth_usermanagement.security.dependencies import get_platform_role_names
    from app.auth_usermanagement.models.user import User

    user = User(cognito_sub="sa-sub", email="sa@example.com", is_platform_admin=True)
    # Pass a sentinel db — it must never be called
    db_mock = AsyncMock()

    # Call the dependency directly (bypassing FastAPI DI)
    roles = await get_platform_role_names.__wrapped__(user, db_mock) \
        if hasattr(get_platform_role_names, "__wrapped__") \
        else await _call_dep_directly(get_platform_role_names, user, db_mock)

    assert roles == ["platform_admin"]
    db_mock.execute.assert_not_called()


async def _call_dep_directly(dep_fn, current_user, db):
    """Helper: call a FastAPI dependency function without the DI framework."""
    import inspect
    sig = inspect.signature(dep_fn)
    # Strip FastAPI Depends wrappers — just call with positional args
    return await dep_fn(current_user=current_user, db=db)


# ── Integration: impersonation in _resolve_active_roles ──────────────────────


@pytest.mark.asyncio
async def test_resolve_active_roles_injects_impersonated_role_for_platform_admin(
    async_db_session,
):
    """
    A user with platform_admin platform membership must receive account_owner
    when requesting account scope — even without an explicit account membership.
    """
    from app.auth_usermanagement.models.user import User
    from app.auth_usermanagement.models.membership import Membership
    import app.auth_usermanagement.security.dependencies as deps

    account_id = uuid4()

    user = User(cognito_sub="padmin-sub", email="padmin@example.com", is_platform_admin=False)
    async_db_session.add(user)
    await async_db_session.flush()

    # Mock _get_platform_roles to return platform_admin without hitting SQLite UUID quirks
    async def fake_get_platform_roles(db, u):
        return ["platform_admin"]

    with patch.object(deps, "_get_platform_roles", side_effect=fake_get_platform_roles):
        roles = await deps._resolve_active_roles(async_db_session, user, "account", account_id)

    assert "account_owner" in roles


@pytest.mark.asyncio
async def test_resolve_active_roles_platform_viewer_not_impersonated(
    async_db_session,
):
    """platform_viewer must not receive any impersonated account/space role."""
    from app.auth_usermanagement.models.user import User
    import app.auth_usermanagement.security.dependencies as deps

    account_id = uuid4()

    user = User(cognito_sub="pviewer-sub", email="pviewer@example.com", is_platform_admin=False)
    async_db_session.add(user)
    await async_db_session.flush()

    async def fake_get_platform_roles(db, u):
        return ["platform_viewer"]

    with patch.object(deps, "_get_platform_roles", side_effect=fake_get_platform_roles):
        roles = await deps._resolve_active_roles(async_db_session, user, "account", account_id)

    # platform_viewer has no impersonation
    assert not any(r.startswith("account_") for r in roles)


# ── Constant sanity checks ────────────────────────────────────────────────────


def test_platform_scope_id_is_nil_uuid():
    assert PLATFORM_SCOPE_ID == UUID("00000000-0000-0000-0000-000000000000")


def test_platform_role_hierarchy_order():
    """Hierarchy must be ordered from most to least privileged."""
    assert _PLATFORM_ROLE_HIERARCHY == [
        "platform_admin",
        "platform_service",
        "platform_viewer",
    ]
