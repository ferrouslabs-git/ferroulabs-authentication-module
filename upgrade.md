# Granular Platform Roles — Upgrade Plan

**Date:** 2026-04-11
**Status:** Proposed
**Scope:** Auth & User Management reusable module
**Motivation:** GrowthGorilla Admin Panel requires tiered platform access (super admin, platform admin, support staff). The current binary `is_platform_admin` flag cannot express this. The fix is a general-purpose pattern reusable across all host apps.

---

## Table of Contents

1. [Problem Statement](#1-problem-statement)
2. [Target Architecture](#2-target-architecture)
3. [YAML Config Changes](#3-yaml-config-changes)
4. [Database Changes](#4-database-changes)
5. [File-by-File Code Changes](#5-file-by-file-code-changes)
6. [Platform User Onboarding Flows](#6-platform-user-onboarding-flows)
7. [RLS Impact](#7-rls-impact)
8. [Test Suite Impact](#8-test-suite-impact)
9. [Migration Sequence](#9-migration-sequence)
10. [Backward Compatibility Contracts](#10-backward-compatibility-contracts)
11. [Verification Checklist](#11-verification-checklist)
12. [Risk Register](#12-risk-register)

---

## 1. Problem Statement

### Current State

Platform access is a binary boolean on the User model:

```python
# models/user.py
is_platform_admin = Column(Boolean, default=False)
```

In `security/dependencies.py`, any user with `is_platform_admin=True` receives a blanket bypass:

```python
if current_user.is_platform_admin:
    ctx = ScopeContext(
        ...,
        active_roles=[],
        resolved_permissions=set(),  # empty — never checked
        is_super_admin=True,         # bypasses all permission checks
    )
```

All 12+ platform route handlers use `ensure_platform_admin()` which checks this boolean. There is no way to grant limited platform access.

### Required State

The admin panel spec defines three distinct platform personas:

| Role | Can View Subscribers | Can Suspend | Can Impersonate | Can Delete Account | Can Manage Staff | Can Configure Platform |
|---|---|---|---|---|---|---|
| `super_admin` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `platform_admin` | ✅ | ✅ | ✅ | ✅ | ❌ | ❌ |
| `platform_support` | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |

This is a universal SaaS pattern. Every host app will eventually need tiered internal operations access.

### Core Principle

Platform roles must follow the **same resolution path** as account/space roles: Membership → role_name → config lookup → resolved permissions → guard checks. No special-case bypass except for `super_admin`.

---

## 2. Target Architecture

### Before

```
User.is_platform_admin (bool)
    ↓
dependencies.py: if True → ScopeContext(is_super_admin=True)
    ↓
All guards bypassed
```

### After

```
User logs in → get_current_user()
    ↓
has_platform_membership(user) → True/False    (replaces is_platform_admin check)
    ↓ True
_resolve_active_roles(db, user, "platform", PLATFORM_SCOPE_ID)
    ↓
returns ["super_admin"] or ["platform_admin"] or ["platform_support"]
    ↓
config.permissions_for_role(role) → resolved permissions
    ↓
ScopeContext(
    active_roles=["platform_admin"],
    resolved_permissions={"accounts:manage", "users:suspend", "platform:impersonate", ...},
    is_super_admin=("super_admin" in active_roles),
)
    ↓
Guards check resolved_permissions — only super_admin bypasses
```

### Key Design Decisions

1. **Platform scope uses Memberships** — same as account/space. The Membership model already supports `scope_type = "platform"`.
2. **`is_platform_admin` becomes a derived property** — True if user has any active platform-scoped membership. Backward-compatible with all existing reads.
3. **`is_super_admin` bypass is preserved** — only for `super_admin` role. Other platform roles go through normal permission resolution.
4. **A well-known `PLATFORM_SCOPE_ID`** constant is used as `scope_id` for platform memberships (since there is no "platform tenant"). Defined once in the module.
5. **Invitation model gains nullable `tenant_id`** — allowing platform-scoped invitations without a tenant.

---

## 3. YAML Config Changes

**File:** `auth_config.yaml`

### New Permissions to Add to `STRUCTURAL_PERMISSIONS`

```
platform:impersonate
subscribers:view
subscribers:manage
platform:manage_staff
```

### Updated Platform Roles

```yaml
roles:
  platform:
    - name: super_admin
      display_name: "Super Admin"
      permissions:
        - platform:configure
        - platform:impersonate
        - platform:manage_staff
        - accounts:manage
        - users:suspend
        - subscribers:view
        - subscribers:manage

    - name: platform_admin
      display_name: "Platform Admin"
      permissions:
        - platform:impersonate
        - accounts:manage
        - users:suspend
        - subscribers:view
        - subscribers:manage

    - name: platform_support
      display_name: "Platform Support"
      permissions:
        - subscribers:view
        - users:suspend
```

### Config Loader Impact

`services/auth_config_loader.py` — **No logic changes required.** The loader already:
- Iterates all `VALID_LAYERS` including `"platform"`
- Treats platform as always-enabled (L103)
- Parses role definitions identically for all layers
- Builds `permission_map`, `role_display_names`, `roles_by_layer` correctly

**Only change:** Add the four new permission strings to `STRUCTURAL_PERMISSIONS` frozen set (L20-31). This is optional — the regex validator already accepts any `[a-z_]+:[a-z_]+` pattern — but documents the canonical vocabulary.

---

## 4. Database Changes

### 4.1 New Constant: Platform Scope ID

```python
# auth_usermanagement/constants.py (new file)
from uuid import UUID

# Well-known UUID for the platform scope.
# All platform-level Memberships use this as scope_id.
PLATFORM_SCOPE_ID = UUID("00000000-0000-0000-0000-000000000001")
```

This avoids nullable `scope_id` on Membership while keeping the existing unique constraint intact.

### 4.2 Alembic Migration: Data Migration for Existing Platform Admins

```sql
-- For every user where is_platform_admin = true,
-- create a platform Membership if one doesn't already exist.
INSERT INTO memberships (id, user_id, role_name, scope_type, scope_id, status, created_at)
SELECT
    gen_random_uuid(),
    u.id,
    'super_admin',
    'platform',
    '00000000-0000-0000-0000-000000000001',
    'active',
    now()
FROM users u
WHERE u.is_platform_admin = true
  AND NOT EXISTS (
    SELECT 1 FROM memberships m
    WHERE m.user_id = u.id
      AND m.scope_type = 'platform'
      AND m.status = 'active'
  );
```

### 4.3 User Model: `is_platform_admin` Becomes a Hybrid Property

```python
# models/user.py — replace the Column with a hybrid property
from sqlalchemy.ext.hybrid import hybrid_property

# Keep the column for backward-compat reads during transition
_is_platform_admin = Column("is_platform_admin", Boolean, default=False)

@hybrid_property
def is_platform_admin(self) -> bool:
    """True if user has any active platform-scoped membership."""
    if self.memberships:
        return any(
            m.scope_type == "platform" and m.status == "active"
            for m in self.memberships
        )
    # Fallback to column during transition (memberships not loaded)
    return self._is_platform_admin

@is_platform_admin.expression
def is_platform_admin(cls):
    """SQL expression for queries like User.is_platform_admin.is_(True)."""
    from .membership import Membership
    return cls.id.in_(
        select(Membership.user_id).where(
            Membership.scope_type == "platform",
            Membership.status == "active",
        )
    )
```

**Alternative (simpler, recommended for Phase 1):** Keep the column AND the Memberships in sync. The column acts as a denormalized cache. `promote_to_platform_admin()` creates a Membership AND sets the column. `demote_from_platform_admin()` removes the Membership AND clears the column. This avoids the hybrid property complexity and all existing code continues working unchanged.

### 4.4 Invitation Model: Nullable `tenant_id`

```python
# models/invitation.py
tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"),
                   nullable=True, index=True)  # nullable for platform invitations
```

**Alembic migration:**

```sql
ALTER TABLE invitations ALTER COLUMN tenant_id DROP NOT NULL;
```

This allows `POST /platform/staff/invite` to create invitations where `tenant_id IS NULL` and `target_scope_type = 'platform'`.

---

## 5. File-by-File Code Changes

### Severity Legend
- 🔴 **Critical** — core logic change, blocks everything downstream
- 🟡 **Moderate** — functional change needed but scoped
- 🟢 **Minimal** — transparent with property approach, or cosmetic

---

### 🔴 `security/dependencies.py` — Core Scope Resolution

**What changes:** The platform admin bypass (L129-139) must resolve actual platform roles instead of granting blanket `is_super_admin=True`.

**Current code (L129-139):**
```python
if current_user.is_platform_admin:
    ctx = ScopeContext(
        user_id=current_user.id,
        scope_type=scope_type,
        scope_id=scope_id,
        active_roles=[],
        resolved_permissions=set(),
        is_super_admin=True,
    )
```

**New code:**
```python
if current_user.is_platform_admin:
    # Resolve platform roles through the same path as account/space
    platform_roles = await _resolve_platform_roles(db, current_user)
    config = get_auth_config()
    resolved: set[str] = set()
    for role in platform_roles:
        resolved |= config.permissions_for_role(role)

    is_super = "super_admin" in platform_roles
    ctx = ScopeContext(
        user_id=current_user.id,
        scope_type=scope_type,
        scope_id=scope_id,
        active_roles=platform_roles,
        resolved_permissions=resolved,
        is_super_admin=is_super,
    )
    request.state.scope_context = ctx
    await _set_rls_vars(db, scope_type, scope_id, is_super_admin=is_super)
    return ctx
```

**New helper function:**
```python
async def _resolve_platform_roles(db: AsyncSession, user: User) -> list[str]:
    """Query active platform-scoped memberships for a user."""
    from ..constants import PLATFORM_SCOPE_ID
    result = await db.execute(
        select(Membership).where(
            Membership.user_id == user.id,
            Membership.scope_type == "platform",
            Membership.scope_id == PLATFORM_SCOPE_ID,
            Membership.status == "active",
        )
    )
    return [m.role_name for m in result.scalars().all()]
```

**RLS variables (L285-290):** The `_set_rls_vars` function currently sets both `app.is_super_admin` and `app.is_platform_admin` to the same value. After the change:

```python
await db.execute(text("SET LOCAL app.is_super_admin = :sa"),
           {"sa": "true" if is_super_admin else "false"})
# is_platform_admin = any platform membership (different from super_admin)
await db.execute(text("SET LOCAL app.is_platform_admin = :ia"),
           {"ia": "true" if is_platform_user else "false"})
```

This requires updating `_set_rls_vars` to accept a separate `is_platform_user` parameter.

**Scope header validation (L200-210):** Currently rejects `scope_type != "account"|"space"`. Platform routes don't pass scope headers — they use `ensure_platform_admin()` directly. No change needed.

---

### 🔴 `services/user_service.py` — Promote / Demote / Delete

**`promote_to_platform_admin(user_id, db)` → `promote_to_platform_role(user_id, role_name, db)`**

Current: `user.is_platform_admin = True`

New:
```python
async def promote_to_platform_role(
    user_id: UUID, role_name: str, db: AsyncSession
) -> User:
    """Grant a platform role by creating a platform Membership."""
    from ..constants import PLATFORM_SCOPE_ID
    user = await get_user_by_id(user_id, db)
    if not user:
        raise ValueError(f"User {user_id} not found")

    # Check for existing platform membership
    result = await db.execute(
        select(Membership).where(
            Membership.user_id == user_id,
            Membership.scope_type == "platform",
            Membership.scope_id == PLATFORM_SCOPE_ID,
            Membership.status == "active",
        )
    )
    existing = result.scalar_one_or_none()

    if existing:
        existing.role_name = role_name  # Change role
    else:
        db.add(Membership(
            user_id=user_id,
            scope_type="platform",
            scope_id=PLATFORM_SCOPE_ID,
            role_name=role_name,
            status="active",
        ))

    # Keep column in sync (Phase 1 backward compat)
    user.is_platform_admin = True
    await db.commit()
    await db.refresh(user)
    return user
```

**`demote_from_platform_admin(user_id, db)` → `revoke_platform_role(user_id, db)`**

Current: `user.is_platform_admin = False` with last-admin guard.

New:
```python
async def revoke_platform_role(user_id: UUID, db: AsyncSession) -> User:
    """Remove all platform roles from a user."""
    from ..constants import PLATFORM_SCOPE_ID
    user = await get_user_by_id(user_id, db)
    if not user:
        raise ValueError(f"User {user_id} not found")

    # Last super_admin guard
    result = await db.execute(
        select(func.count()).select_from(Membership).where(
            Membership.scope_type == "platform",
            Membership.scope_id == PLATFORM_SCOPE_ID,
            Membership.role_name == "super_admin",
            Membership.status == "active",
        )
    )
    super_admin_count = result.scalar()

    # Check if this user is a super_admin before blocking
    user_role_result = await db.execute(
        select(Membership).where(
            Membership.user_id == user_id,
            Membership.scope_type == "platform",
            Membership.scope_id == PLATFORM_SCOPE_ID,
            Membership.status == "active",
        )
    )
    user_membership = user_role_result.scalar_one_or_none()

    if user_membership and user_membership.role_name == "super_admin" and super_admin_count <= 1:
        raise ValueError("Cannot remove the last platform administrator")

    if user_membership:
        user_membership.status = "removed"

    # Keep column in sync
    user.is_platform_admin = False
    await db.commit()
    await db.refresh(user)
    return user
```

**`delete_user(user_id, db)`:** The guard at L208 (`if user.is_platform_admin`) works unchanged if the column stays in sync.

---

### 🟡 `api/platform_user_routes.py` — Promote/Demote Endpoints

**Promote endpoint (L151-180):**

Current: `PATCH /platform/users/{user_id}/promote` — no body, toggles boolean.

New: Accept optional role in request body, default to `super_admin` for backward compat.

```python
from pydantic import BaseModel

class PlatformRoleRequest(BaseModel):
    role: str = "super_admin"

@router.patch("/platform/users/{user_id}/promote")
async def promote_platform_admin_account(
    user_id: UUID,
    body: PlatformRoleRequest = PlatformRoleRequest(),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    ensure_platform_admin(current_user, "promote")
    promoted_user = await promote_to_platform_role(user_id, body.role, db)
    ...
```

**Demote endpoint (L183-220):** Calls `revoke_platform_role()` instead of `demote_from_platform_admin()`.

**New endpoint — Change platform role:**
```python
@router.patch("/platform/users/{user_id}/role")
async def change_platform_role(
    user_id: UUID,
    body: PlatformRoleRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Change a platform user's role without full demote+promote cycle."""
    ensure_platform_admin(current_user, "change role for")
    ...
```

**Guard refinement (future, not Phase 1):** Replace `ensure_platform_admin(current_user, "promote")` with `Depends(require_permission("platform:manage_staff"))`. This restricts who can manage other platform users. Deferred to avoid changing all 12+ callsites at once.

---

### 🟡 `api/route_helpers.py` — Guard Functions

**`ensure_platform_admin()` (L31-36):** No change in Phase 1. Reads `user.is_platform_admin` which stays in sync with Memberships. In Phase 2, convert to a FastAPI dependency:

```python
# Phase 2 target
def require_platform_access(ctx: ScopeContext = Depends(get_scope_context)) -> ScopeContext:
    """Require any active platform membership."""
    if not ctx.active_roles:  # no platform roles resolved
        raise HTTPException(403, "Platform access required")
    return ctx
```

**`build_user_status_response()` (L48):** No change — reads `user.is_platform_admin` which works as column or property.

**`ensure_tenant_access()` (L27):** Deprecated. No change.

---

### 🟡 `services/user_management_service.py`

**`list_platform_users()` (L51-90):** No functional change. Reads `user.is_platform_admin` for serialization. Optionally, also include the user's platform role name in the response:

```python
# Add to each user dict:
"platform_role": next(
    (m.role_name for m in user.memberships
     if m.scope_type == "platform" and m.status == "active"),
    None,
),
```

**`update_user_role()` (L103):** `actor_is_platform_admin` parameter stays. Callers pass the value from `current_user.is_platform_admin`. No change.

---

### 🟡 `services/invitation_service.py` — Platform Invitations

**`create_invitation()` (L40-87):** Currently requires `tenant_id`. After the nullable migration, platform invitations pass `tenant_id=None`:

```python
# Existing code at L72-73:
resolved_scope_type = target_scope_type or "account"
resolved_scope_id = target_scope_id or tenant_id

# Becomes:
resolved_scope_type = target_scope_type or ("platform" if tenant_id is None else "account")
resolved_scope_id = target_scope_id or tenant_id or PLATFORM_SCOPE_ID
```

**`accept_invitation()` (L103-165):** Works unchanged. Creates a Membership with `scope_type` and `scope_id` from the invitation. A platform invitation produces a platform Membership automatically.

One addition: after accepting a platform invitation, sync `user.is_platform_admin = True`:

```python
# After membership creation, if scope_type == "platform":
if invitation.target_scope_type == "platform":
    user.is_platform_admin = True
```

---

### 🟢 `models/membership.py` — No Changes

The model already supports `scope_type = "platform"`. The unique constraint `(user_id, role_name, scope_type, scope_id)` works correctly for platform memberships.

---

### 🟢 `security/scope_context.py` — No Changes

`is_super_admin` field and `has_permission()` / `has_any_permission()` / `has_all_permissions()` methods are unchanged. They already implement the correct bypass logic.

---

### 🟢 `security/guards.py` — No Changes

`require_super_admin` checks `ctx.is_super_admin` — correctly restricts to super_admin only.

`require_permission()`, `require_any_permission()`, `require_all_permissions()` — all check `resolved_permissions` which will now be populated for platform users. These "just work" for granular platform access.

---

### 🟢 `security/tenant_context.py` — No Changes

Deprecated. Populated from `ScopeContext.is_super_admin` via `get_tenant_context()`. Works transparently.

---

### 🟢 `security/tenant_middleware.py` — No Changes

Does not read `is_platform_admin` or create DB sessions. Compliant with copilot-instructions Rule 3.

---

### 🟢 `schemas/user_management.py` — Minimal Change

`PlatformUserResponse.is_platform_admin: bool` stays. Optionally add:

```python
platform_role: str | None = None  # The user's platform role name, if any
```

---

### 🟢 `api/config_routes.py` — No Changes

`GET /config/roles` reads from `config.roles_by_layer` which already includes platform roles. New roles appear automatically.

---

### 🟢 `api/tenant_routes.py` — No Changes

Four reads of `current_user.is_platform_admin` (L107, L135, L178, L199) work transparently since the column stays in sync.

---

### 🟢 `api/platform_tenant_routes.py` — No Changes

Seven `ensure_platform_admin()` callsites work unchanged.

---

### 🟢 `config.py` (module settings) — No Changes

Module-specific settings only. No platform role config needed here.

---

### 🟢 `database.py` (DB shim) — No Changes

Host-owned DB re-export. Untouched.

---

## 6. Platform User Onboarding Flows

### Flow A: Invite New Support Staff (Primary)

```
Super Admin → POST /platform/staff/invite
    body: { email: "support@company.com", role: "platform_support" }
    ↓
create_invitation(tenant_id=None, target_scope_type="platform",
                  target_scope_id=PLATFORM_SCOPE_ID,
                  target_role_name="platform_support")
    ↓
Invitation email sent with token
    ↓
Target user signs up via Cognito → POST /auth/sync
    ↓
User accepts invitation → POST /invitations/{token}/accept
    ↓
Membership(scope_type="platform", scope_id=PLATFORM_SCOPE_ID,
           role_name="platform_support") created
    ↓
user.is_platform_admin = True (sync)
    ↓
User can now access /admin with platform_support permissions
```

**New endpoint required:**
```python
# api/platform_user_routes.py
@router.post("/platform/staff/invite")
async def invite_platform_staff(
    body: PlatformStaffInviteRequest,  # { email: str, role: str }
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Invite a user to a platform role (super_admin only)."""
    # Only super_admin or users with platform:manage_staff can invite staff
    ensure_platform_admin(current_user, "invite platform staff")
    # Validate role exists in platform layer
    config = get_auth_config()
    platform_roles = {r["name"] for r in config.roles_by_layer.get("platform", [])}
    if body.role not in platform_roles:
        raise HTTPException(400, f"Invalid platform role: {body.role}")
    ...
```

### Flow B: Promote Existing User

```
Super Admin → PATCH /platform/users/{user_id}/promote
    body: { role: "platform_admin" }  (optional, defaults to super_admin)
    ↓
promote_to_platform_role(user_id, role_name="platform_admin", db)
    ↓
Membership created + user.is_platform_admin = True
```

### Flow C: Bootstrap First Super Admin

Unchanged. Existing approaches work:
- Environment variable `BOOTSTRAP_ADMIN_EMAIL` — auto-promote on first sync
- CLI command / Alembic data migration
- The data migration in §4.2 handles existing `is_platform_admin=True` users

---

## 7. RLS Impact

### Current RLS Variables

```sql
SET LOCAL app.is_super_admin = 'true'|'false';
SET LOCAL app.is_platform_admin = 'true'|'false';
```

Currently both are set to the same value in `_set_rls_vars()`.

### After Change

```sql
-- Only super_admin role gets this
SET LOCAL app.is_super_admin = 'true'|'false';
-- Any platform membership gets this (for backward-compat RLS policies)
SET LOCAL app.is_platform_admin = 'true'|'false';
```

**Function signature change:**
```python
async def _set_rls_vars(
    db: AsyncSession,
    scope_type: str,
    scope_id: UUID,
    is_super_admin: bool,
    is_platform_user: bool = False,  # new parameter
) -> None:
```

### Existing RLS Policies

If any existing RLS policies check `app.is_platform_admin`, they will still grant access to all platform users (super_admin, platform_admin, platform_support). If fine-grained RLS is needed per platform role, new policies referencing `app.is_super_admin` specifically should be created. This is a host app concern.

**Testing requirement:** Per copilot-instructions Rule 10, any RLS changes require `RUN_POSTGRES_RLS_TESTS=1` with a PostgreSQL `DATABASE_URL`.

---

## 8. Test Suite Impact

### Tests That Set `User(is_platform_admin=True)` Directly

These tests create users with the boolean flag. With Phase 1 (column kept in sync), **all pass unchanged**:

| File | Test Count | Change Needed |
|---|---|---|
| `test_user_service.py` | 7 tests | 🔴 Must update — tests `promote_to_platform_admin` / `demote_from_platform_admin` directly |
| `test_user_suspension_api.py` | 7 tests | 🟢 Pass unchanged (read `is_platform_admin` on User) |
| `test_platform_user_delete_api.py` | 3 tests | 🟢 Pass unchanged |
| `test_tenant_detail_api.py` | 3 tests | 🟢 Pass unchanged |
| `test_cognito_admin_ops.py` | 1 test | 🟢 Pass unchanged |
| `test_medium_priority_api.py` | varies | 🟢 Pass unchanged |
| `test_route_integration.py` | 1 test | 🟢 Pass unchanged |
| `test_trustos_gap_features.py` | varies | 🟢 Pass unchanged |

### Tests That Construct Context Objects Inline

These construct `ScopeContext(is_super_admin=...)` or `TenantContext(is_platform_admin=...)` without DB interaction. **All pass unchanged:**

| File | Change Needed |
|---|---|
| `test_permission_guards.py` | 🟢 Pass unchanged |
| `test_context_models.py` | 🟢 Pass unchanged |
| `test_guards.py` | 🟢 Pass unchanged |
| `test_e2e_auth_lifecycle.py` | 🟢 Pass unchanged |

### Tests That Hit Scope Resolution

These test the actual `get_scope_context` dependency, which is the critical path:

| File | Test | Change Needed |
|---|---|---|
| `test_scope_context.py` | `test_super_admin_bypasses_membership_check` | 🟡 Needs platform Membership fixture alongside `is_platform_admin=True` |
| `test_scope_context.py` | `test_platform_admin_space_access_without_membership` | 🟡 Same — needs platform Membership |
| `test_scope_context.py` | `test_deprecated_tenant_context_platform_admin` | 🟡 Same |

### Tests That Must Be Updated

| File | What Changes |
|---|---|
| `test_user_service.py` | Promote/demote tests: assert Membership creation/removal instead of boolean toggle. "Last admin" test: assert on Membership count query. |
| `test_scope_context.py` | Platform admin fixtures: add platform Membership alongside `is_platform_admin=True`. |
| `test_config_routes_api.py` | Already creates platform Membership — likely passes unchanged. Verify. |
| `test_platform_tenant_api.py` | Already creates Memberships alongside boolean — likely passes unchanged. Verify. |
| `test_row_level_security.py` | If `_set_rls_vars` signature changes, update session variable setup. |

### New Tests Required

| Test | Purpose |
|---|---|
| `test_platform_role_resolution` | Verify `_resolve_platform_roles()` returns correct role names from Memberships. |
| `test_platform_admin_gets_permissions_not_bypass` | `platform_admin` user has `accounts:manage` but not `platform:configure`. |
| `test_platform_support_limited_access` | `platform_support` user can suspend but cannot delete or impersonate. |
| `test_promote_to_specific_role` | `promote_to_platform_role(user_id, "platform_support")` creates correct Membership. |
| `test_platform_invitation_flow` | Create invitation with `tenant_id=None`, accept it, verify platform Membership. |
| `test_super_admin_still_bypasses` | Regression: `super_admin` still passes `require_permission("anything")`. |

### Shared Fixture (Add to `conftest.py`)

```python
@pytest.fixture
def platform_admin_user(db_session):
    """User with platform_admin role via Membership."""
    from app.auth_usermanagement.constants import PLATFORM_SCOPE_ID
    user = User(email="admin@test.com", cognito_sub="admin-sub", is_platform_admin=True)
    db_session.add(user)
    db_session.flush()
    membership = Membership(
        user_id=user.id,
        scope_type="platform",
        scope_id=PLATFORM_SCOPE_ID,
        role_name="platform_admin",
        status="active",
    )
    db_session.add(membership)
    db_session.flush()
    return user

@pytest.fixture
def super_admin_user(db_session):
    """User with super_admin role via Membership."""
    ...  # same pattern, role_name="super_admin"

@pytest.fixture
def support_user(db_session):
    """User with platform_support role via Membership."""
    ...  # same pattern, role_name="platform_support"
```

---

## 9. Migration Sequence

### Phase 1: Dual-Write (Backward Compatible)

All changes maintain the `is_platform_admin` column in sync with Memberships. No existing behavior breaks.

| Step | Task | Risk |
|---|---|---|
| 1 | Add `PLATFORM_SCOPE_ID` constant | None |
| 2 | Alembic: make `invitations.tenant_id` nullable | Low — existing invitations unaffected |
| 3 | Alembic: data migration — create platform Memberships for existing `is_platform_admin=True` users | Low — additive only |
| 4 | Update `promote_to_platform_admin` → `promote_to_platform_role` (creates Membership + sets boolean) | Medium — service function signature change |
| 5 | Update `demote_from_platform_admin` → `revoke_platform_role` (removes Membership + clears boolean) | Medium — same |
| 6 | Update `dependencies.py` `get_scope_context` — resolve platform roles from Memberships | 🔴 Critical — this is the core behavioral change |
| 7 | Add new platform permissions to YAML config | Low |
| 8 | Update `_set_rls_vars` to differentiate `is_super_admin` vs `is_platform_admin` | Medium — RLS policy impact |
| 9 | Add promote endpoint body param (`role` field) | Low |
| 10 | Add `POST /platform/staff/invite` endpoint | Low |
| 11 | Update tests | Medium |

### Phase 2: Column Deprecation (Future, Optional)

| Step | Task |
|---|---|
| 1 | Convert `is_platform_admin` to hybrid property |
| 2 | Remove column from DB |
| 3 | Update all tests to use Membership fixtures exclusively |
| 4 | Remove backward-compat boolean sync from promote/demote |

Phase 2 is **not required** for the admin panel. It's a cleanup step for when the codebase is stable.

---

## 10. Backward Compatibility Contracts

| Consumer | Contract | Maintained? |
|---|---|---|
| `user.is_platform_admin` reads (all route files) | Returns `True` for any user with a platform Membership | ✅ Column stays in sync |
| `ensure_platform_admin()` guard | Still gates admin panel access for all platform roles | ✅ Unchanged |
| `ScopeContext.is_super_admin` | Only `True` for `super_admin` role (was: all platform admins) | ⚠️ **Breaking for non-super platform admins** — this is the intended behavioral change |
| `require_super_admin` guard | Only passes for `super_admin` | ✅ Unchanged (was already correct) |
| `require_permission(p)` guard | Now checks `resolved_permissions` for platform users (was: bypassed) | ⚠️ **Breaking** — `platform_admin` and `platform_support` must have permissions granted in YAML |
| `GET /config/roles` response | Includes new platform roles automatically | ✅ Config loader handles it |
| Deprecated `TenantContext.is_platform_admin` | `True` when `ScopeContext.is_super_admin` is `True` | ⚠️ Now only `True` for `super_admin`, not all platform users |
| PostgreSQL RLS `app.is_platform_admin` | Set to `'true'` for any platform user | ✅ Updated in `_set_rls_vars` |
| PostgreSQL RLS `app.is_super_admin` | Set to `'true'` only for `super_admin` | ⚠️ Now differs from `app.is_platform_admin` |
| `POST /invitations/{token}/accept` | Creates Membership for platform invitations | ✅ Works — scope_type flows through |
| Existing Alembic migrations | No conflict — additive data migration only | ✅ |

### Breaking Change Summary

The **only** breaking change is: users with `is_platform_admin=True` who are assigned `platform_admin` or `platform_support` (not `super_admin`) will no longer bypass all permission checks. This is the **entire point** of the upgrade. Existing `super_admin` users experience zero behavior change.

---

## 11. Verification Checklist

```bash
# Standard test suite
pytest -q tests/

# Platform role specific
pytest -q tests/test_user_service.py tests/test_scope_context.py tests/test_permission_guards.py -v

# RLS verification (REQUIRED per copilot-instructions Rule 10)
RUN_POSTGRES_RLS_TESTS=1 DATABASE_URL=postgresql+asyncpg://... pytest -q tests/test_row_level_security.py

# Full Cognito integration (if promote/demote touches Cognito)
RUN_COGNITO_TESTS=1 pytest -q tests/test_cognito_integration.py

# Guardrails (ensure no DB ownership violations)
pytest -q tests/test_db_runtime_guardrails.py tests/test_db_ownership_boundary.py
```

### Manual Verification

- [ ] Existing super admin can log in and access all admin panel features
- [ ] New `platform_admin` user can view + manage subscribers but cannot configure platform
- [ ] New `platform_support` user can view subscribers + suspend but cannot impersonate or delete
- [ ] `platform_support` user is blocked by `require_permission("platform:impersonate")`
- [ ] Invitation with `tenant_id=None` creates a platform Membership on acceptance
- [ ] Promote endpoint with `{ "role": "platform_support" }` creates correct Membership
- [ ] Demote of last super_admin is blocked
- [ ] `GET /config/roles` returns all three platform roles

---

## 12. Risk Register

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Boolean column and Membership get out of sync | Medium | High — user locked out or has wrong access | Phase 1: all write paths update both. Add DB trigger as safety net. |
| Existing tests break due to missing platform Memberships | High | Low — test-only, caught in CI | Add shared fixtures to `conftest.py` before changing dependencies.py. |
| RLS policies depend on `app.is_platform_admin = app.is_super_admin` being equal | Low | Medium — data leak for non-super platform users | Audit existing RLS policies before deployment. Run `RUN_POSTGRES_RLS_TESTS=1`. |
| `_resolve_platform_roles()` adds a DB query on every request for platform users | Low | Low — single indexed query, same as account/space resolution | Membership query is already indexed on `(user_id, scope_type)`. |
| Host apps relying on `TenantContext.is_platform_admin` for non-super-admin behavior | Low | Medium — deprecated context now `False` for non-super platform users | Document in changelog. Deprecation period already set (2026-05-20). |
| Invitation `tenant_id` nullable breaks existing invitation queries | Low | Medium — null safety in queries | Audit all `Invitation.tenant_id` queries; add `IS NOT NULL` where needed. |

---

## Summary

| Metric | Value |
|---|---|
| Files changed (critical) | 2 (`dependencies.py`, `user_service.py`) |
| Files changed (moderate) | 4 (`platform_user_routes.py`, `route_helpers.py`, `user_management_service.py`, `invitation_service.py`) |
| Files unchanged | 10+ (guards, contexts, middleware, config loader, schemas, tenant routes, etc.) |
| New files | 1 (`constants.py`) |
| Alembic migrations | 2 (nullable tenant_id + platform Membership data migration) |
| New endpoints | 2 (`POST /platform/staff/invite`, `PATCH /platform/users/{id}/role`) |
| Modified endpoints | 2 (promote gains body param, demote calls new service) |
| New tests | ~6 |
| Updated tests | ~10 |
| Passes unchanged | ~40+ |
