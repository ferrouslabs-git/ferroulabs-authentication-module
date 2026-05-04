# Plan: Add Platform Owner Roles

**Branch:** `auth_add_new_users`  
**Scope:** Backend only (no DB schema changes required)  
**Estimated effort:** 1 backend day

---

## Context & Design Decisions

### Role Hierarchy

```
super_admin                  ← DB boolean flag (is_platform_admin), bypasses all checks
  │
  └─ platform_admin          ← Membership-based, scope_type="platform"
  └─ platform_service        ← Membership-based, scope_type="platform"
  └─ platform_viewer         ← Membership-based, scope_type="platform"
        │
        └─ account_owner / account_admin / account_member
                 └─ space_admin / space_member / space_viewer
```

### Platform Scope ID

Platform is a singleton. There is no table for it. Requests to platform-scoped routes pass:

```
X-Scope-Type: platform
X-Scope-ID:   00000000-0000-0000-0000-000000000000
```

This nil UUID is the canonical platform ID. It is a constant, not seeded to a table.  
A helper `PLATFORM_SCOPE_ID = UUID("00000000-0000-0000-0000-000000000000")` is added to `security/dependencies.py`.

### Impersonation Rule

When `platform_admin` or `platform_service` sends a request with `X-Scope-Type: account` or `X-Scope-Type: space`, they are granted derived membership roles automatically — no actual membership record is needed in that account/space.

| Platform role     | Impersonated account role | Impersonated space role |
|-------------------|--------------------------|------------------------|
| platform_admin    | account_owner             | space_admin            |
| platform_service  | account_member            | space_member           |
| platform_viewer   | *(no impersonation)*      | *(no impersonation)*   |

`platform_viewer` can only access platform-scoped routes. They cannot descend into accounts or spaces.

---

## Task 1 — `auth_config.yaml`: Add the three platform roles

File: `backend/app/auth_usermanagement/auth_config.yaml`

Add under `roles.platform` alongside the existing `super_admin`:

```yaml
    - name: platform_admin
      display_name: "Platform Admin"
      permissions:
        - platform:configure
        - accounts:manage
        - users:suspend

    - name: platform_service
      display_name: "Platform Service"
      permissions:
        - accounts:manage

    - name: platform_viewer
      display_name: "Platform Viewer"
      permissions:
        - account:read
```

> `super_admin` stays in YAML for DB seeding consistency. Its enforcement path remains the boolean flag — not a membership record.

---

## Task 2 — `security/dependencies.py`: Accept `platform` scope + impersonation helpers

File: `backend/app/auth_usermanagement/security/dependencies.py`

**Change 1** — Add platform constant near the top of the file:

```python
PLATFORM_SCOPE_ID = UUID("00000000-0000-0000-0000-000000000000")
```

**Change 2** — In `_parse_scope_headers()`, extend the allowed scope types:

```python
# Before
if scope_type not in ("account", "space"):
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"Invalid X-Scope-Type: '{scope_type}'. Must be 'account' or 'space'.",
    )

# After
if scope_type not in ("account", "space", "platform"):
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"Invalid X-Scope-Type: '{scope_type}'. Must be 'account', 'space', or 'platform'.",
    )
```

**Change 3** — In `_resolve_active_roles()`, inject impersonation before the normal membership lookup:

```python
async def _resolve_active_roles(
    db: AsyncSession,
    current_user: User,
    scope_type: str,
    scope_id: UUID,
) -> list[str]:
    # Check platform memberships for impersonation into account/space scopes
    if scope_type in ("account", "space"):
        platform_roles = await _get_platform_roles(db, current_user)
        impersonated = _impersonate_downstream(platform_roles, scope_type)
        if impersonated:
            return impersonated  # platform role takes over; skip real membership lookup

    # Normal membership lookup (unchanged)
    result = await db.execute(
        select(Membership).where(
            Membership.user_id == current_user.id,
            Membership.scope_type == scope_type,
            Membership.scope_id == scope_id,
            Membership.status == "active",
        )
    )
    ...
```

**Change 4** — Add two new helper functions:

```python
async def _get_platform_roles(db: AsyncSession, user: User) -> list[str]:
    """Return active platform-scope role names for a user."""
    result = await db.execute(
        select(Membership).where(
            Membership.user_id == user.id,
            Membership.scope_type == "platform",
            Membership.status == "active",
        )
    )
    return [m.role_name for m in result.scalars().all()]


_PLATFORM_DOWNSTREAM_ROLES: dict[str, dict[str, str]] = {
    "platform_admin": {
        "account": "account_owner",
        "space": "space_admin",
    },
    "platform_service": {
        "account": "account_member",
        "space": "space_member",
    },
}

def _impersonate_downstream(platform_roles: list[str], scope_type: str) -> list[str]:
    """
    Derive downstream roles for platform_admin/service when they request
    access to an account or space scope.
    Returns empty list if the platform role carries no impersonation
    (e.g. platform_viewer).
    """
    derived: list[str] = []
    for role in platform_roles:
        mapping = _PLATFORM_DOWNSTREAM_ROLES.get(role, {})
        downstream = mapping.get(scope_type)
        if downstream:
            derived.append(downstream)
    return derived
```

---

## Task 3 — `security/tenant_middleware.py`: Accept `platform` in scope validation

File: `backend/app/auth_usermanagement/security/tenant_middleware.py`

One line change in the middleware scope validation:

```python
# Before
if scope_type not in ("account", "space"):

# After
if scope_type not in ("account", "space", "platform"):
```

The middleware already skips all `/platform/*` routes (they don't need scope headers). This change only affects requests that explicitly pass `X-Scope-Type: platform` to platform-scoped API routes.

---

## Task 4 — `api/route_helpers.py`: Add `ensure_platform_role()` guard

File: `backend/app/auth_usermanagement/api/route_helpers.py`

Add alongside the existing `ensure_platform_admin`:

```python
_PLATFORM_ROLE_HIERARCHY = ["platform_admin", "platform_service", "platform_viewer"]

def ensure_platform_role(
    current_user: User,
    platform_roles: list[str],
    minimum_role: str,
    action: str,
) -> None:
    """
    Raise 403 if user doesn't hold at least `minimum_role` on the platform.
    super_admin (is_platform_admin boolean) always passes regardless.
    """
    if current_user.is_platform_admin:
        return
    min_idx = _PLATFORM_ROLE_HIERARCHY.index(minimum_role)
    for role in platform_roles:
        if role in _PLATFORM_ROLE_HIERARCHY:
            if _PLATFORM_ROLE_HIERARCHY.index(role) <= min_idx:
                return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=f"Platform role '{minimum_role}' or higher required to {action}.",
    )
```

> `ensure_platform_admin` stays in place. It is only replaced on routes that need differentiated access levels. Both helpers coexist.

---

## Task 5 — Platform routes: Switch to granular role checks

Files: `backend/app/auth_usermanagement/api/platform_tenant_routes.py`  
       `backend/app/auth_usermanagement/api/platform_user_routes.py`

### Access level mapping

| Action | Minimum platform role |
|--------|-----------------------|
| List tenants / users / audit events | `platform_viewer` |
| Suspend / unsuspend tenant or user | `platform_service` |
| Trigger cleanup | `platform_service` |
| Reset Cognito password | `platform_service` |
| Delete tenant / delete user | `platform_admin` |
| Promote / demote super_admin flag | `platform_admin` |

### Pattern for each route

```python
# Before
ensure_platform_admin(current_user, "suspend tenant")

# After — add platform roles lookup then call ensure_platform_role
platform_roles = await _get_platform_roles(db, current_user)
ensure_platform_role(current_user, platform_roles, "platform_service", "suspend tenant")
```

Import `_get_platform_roles` from `security.dependencies` (export it from `security/__init__.py`).

---

## Task 6 — `services/invitation_service.py`: Allow platform-scoped invitations

File: `backend/app/auth_usermanagement/services/invitation_service.py`

The `tenant_id` FK on `Invitation` currently requires a real tenant. For platform invitations there is no tenant.

**Short-term approach (no schema change):** Use the nil UUID as a sentinel tenant ID for platform invitations, and seed a dummy platform "tenant" row at migration time (Task 7).

In `create_invitation()`:

```python
from ..security.dependencies import PLATFORM_SCOPE_ID

# When inviting to platform scope, use the nil UUID as sentinel tenant_id
if target_scope_type == "platform":
    tenant_id = PLATFORM_SCOPE_ID
```

A new route `POST /platform/invite` (in `platform_user_routes.py`) should be added to issue platform-scoped invitations. This route requires `platform_admin` role (only platform_admin can grant platform access to new users).

---

## Task 7 — Alembic: Upsert new roles + seed platform sentinel

File: `backend/alembic/versions/` — new revision

Two things in a single migration:

**1. Upsert the three new role definitions:**

```sql
INSERT INTO role_definitions (name, layer, display_name, is_builtin, created_at)
VALUES
    ('platform_admin',   'platform', 'Platform Admin',   true, NOW()),
    ('platform_service', 'platform', 'Platform Service', true, NOW()),
    ('platform_viewer',  'platform', 'Platform Viewer',  true, NOW())
ON CONFLICT (name) DO UPDATE
    SET display_name = EXCLUDED.display_name,
        is_builtin   = EXCLUDED.is_builtin;
```

**2. Insert permission grants for each role** (matching YAML permissions).

**3. Seed the platform sentinel tenant row** (for invitation FK):

```sql
INSERT INTO tenants (id, name, plan, status, created_at, updated_at)
VALUES (
    '00000000-0000-0000-0000-000000000000',
    '__platform__',
    'platform',
    'active',
    NOW(),
    NOW()
) ON CONFLICT (id) DO NOTHING;
```

---

## Task 8 — Tests

New test file: `backend/tests/test_platform_roles.py`

| # | Test |
|---|------|
| 1 | `platform_admin` with `X-Scope-Type: platform` gets platform permissions resolved |
| 2 | `platform_admin` with `X-Scope-Type: account` gets impersonated `account_owner` |
| 3 | `platform_service` with `X-Scope-Type: space` gets impersonated `space_member` |
| 4 | `platform_viewer` with `X-Scope-Type: account` is denied (no impersonation) |
| 5 | `platform_viewer` can call platform read routes (list tenants) |
| 6 | `platform_service` can suspend a tenant; receives 403 on delete |
| 7 | `platform_admin` can delete a tenant |
| 8 | `super_admin` boolean bypasses all platform role checks — unchanged behaviour |
| 9 | Platform invitation creates membership with `scope_type = "platform"` |
| 10 | `_parse_scope_headers` accepts `platform` as a valid scope type |

---

## Files Changed Summary

| File | Change type |
|------|------------|
| `auth_config.yaml` | Add 3 platform roles with permissions |
| `security/dependencies.py` | Accept platform scope; impersonation helpers; `PLATFORM_SCOPE_ID` constant |
| `security/tenant_middleware.py` | Accept `platform` in scope validation |
| `api/route_helpers.py` | Add `ensure_platform_role()` |
| `api/platform_tenant_routes.py` | Swap guards to granular platform role checks |
| `api/platform_user_routes.py` | Swap guards + add `POST /platform/invite` |
| `services/invitation_service.py` | Handle platform-scoped invitations |
| `alembic/versions/<new>.py` | Upsert 3 roles; seed platform sentinel tenant |
| `tests/test_platform_roles.py` | New test file (10 tests) |

## Files NOT Changed

| File | Reason |
|------|--------|
| `models/membership.py` | Already supports `scope_type = "platform"` |
| `models/user.py` | `is_platform_admin` boolean stays as super_admin bootstrap |
| `models/role_definition.py` | No schema change needed |
| `security/guards.py` | `require_super_admin` and `require_permission` unchanged |
| `security/scope_context.py` | No change |

---

## What super_admin Does NOT Change

- `is_platform_admin = True` on the User record still bypasses every membership and permission check.
- `require_super_admin` guard still works exactly as today.
- The promote/demote endpoints still manage the boolean flag.
- Assigning a user `platform_admin` membership does **not** set `is_platform_admin`. They are completely independent.

super_admin is the break-glass account for app creators. Platform roles are the managed-access layer for platform operators.
