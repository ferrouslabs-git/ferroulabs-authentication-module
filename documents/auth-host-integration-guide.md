# Host Integration Guide — ferrouslabs-auth

> Deeper reference companion to the quickstart. Covers domain mapping, extension patterns, service hooks, scope architecture, frontend integration, and advanced configuration.

---

## Table of Contents

1. [Terminology Mapping](#1-terminology-mapping)
2. [Linking Host Tables to Module Tables](#2-linking-host-tables-to-module-tables)
3. [Extending Module Entities](#3-extending-module-entities)
4. [Handling an Existing Users Table](#4-handling-an-existing-users-table)
5. [Service Hooks and Event Patterns](#5-service-hooks-and-event-patterns)
6. [Scope Architecture — Adapting to Any Application](#6-scope-architecture)
7. [Working Examples](#7-working-examples)
8. [Frontend Integration Details](#8-frontend-integration-details)
9. [API Versioning](#9-api-versioning)
10. [Suspended-User JWT Behavior](#10-suspended-user-jwt-behavior)
11. [Host Integration Contract](#11-host-integration-contract)

---

## 1. Terminology Mapping

The module uses generic names internally (`Tenant`, `Space`, `User`). You control what users see via `auth_config.yaml` — **no backend code changes needed**.

### Rename via YAML

```yaml
layers:
  account:
    enabled: true
    display_name: "Company"          # was "Account"
  space:
    enabled: true
    display_name: "Department"       # was "Space"
```

Common mappings:

| Your Domain Term | Module Internal Name | YAML `display_name` |
|-----------------|---------------------|---------------------|
| Company | Tenant (`tenants` table) | `layers.account.display_name: "Company"` |
| Organization | Tenant | `"Organization"` |
| Workspace | Tenant | `"Workspace"` |
| Portfolio | Tenant | `"Portfolio"` |
| Team | Space (`spaces` table) | `layers.space.display_name: "Team"` |
| Project | Space | `"Project"` |
| Department | Space | `"Department"` |

### Two-layer apps (no sub-grouping)

If your app only has users-in-organizations (no sub-groups):

```yaml
layers:
  account: { enabled: true, display_name: "Organization" }
  space:   { enabled: false }
```

---

## 2. Linking Host Tables to Module Tables

The module's `tenants`, `users`, and `spaces` tables use **UUID primary keys**. Your host domain tables should reference them via foreign keys.

### Pattern: Host table references module table

```python
# In your host app's models (NOT inside auth_usermanagement/)
from app.database import Base
from sqlalchemy import Column, String, ForeignKey, DateTime
from sqlalchemy.dialects.postgresql import UUID
from uuid import uuid4

class Project(Base):
    __tablename__ = "projects"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    name = Column(String(255), nullable=False)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
```

### FK rules

| Rule | Why |
|------|-----|
| Always FK **from** host tables **to** module tables | Module tables are the source of truth for identity and tenancy |
| Never add FKs from module tables to host tables | Creates a dependency from the reusable module to your specific app |
| Use `ondelete="CASCADE"` for tenant FKs | Cleans up host data when a tenant is deleted |
| Use `ondelete="SET NULL"` for user FKs | Preserves records if a user is deleted |
| All module PKs are UUID v4 | Your host tables must use UUID columns for FK references |

### Querying with scope context

The module's `ScopeContext` (from permission guards) gives you the current tenant/space ID:

```python
@router.get("/projects")
async def list_projects(
    ctx: ScopeContext = Depends(require_permission("data:read")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Project).where(Project.tenant_id == ctx.scope_id)
    )
    return result.scalars().all()
```

---

## 3. Extending Module Entities

Need extra fields on users or tenants (e.g., `logo_url`, `stripe_customer_id`)? **Don't modify the module's model files** — create extension tables in your host app.

### Pattern: Extension table (one-to-one)

```python
# Host-owned model, e.g., app/models/tenant_profile.py
from app.database import Base
from sqlalchemy import Column, String, ForeignKey
from sqlalchemy.dialects.postgresql import UUID

class TenantProfile(Base):
    __tablename__ = "tenant_profiles"
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    logo_url = Column(String(500))
    stripe_customer_id = Column(String(255))
    billing_email = Column(String(255))

class UserProfile(Base):
    __tablename__ = "user_profiles"
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    phone_number = Column(String(50))
    avatar_url = Column(String(500))
    timezone = Column(String(50))
```

**Why not modify the module models?** Keeps the module updatable — pulling upstream changes won't conflict with your customizations.

---

## 4. Handling an Existing Users Table

### Option A: Replace with the module's (recommended for new/pre-launch apps)

1. Migrate existing user data into the module's `users` table schema
2. Update host FKs to point to the new `users.id`
3. Create `UserProfile` extension table for any custom columns
4. Drop old user table

### Option B: Bridge table (existing production app)

```python
class UserBridge(Base):
    __tablename__ = "user_bridge"
    legacy_user_id = Column(Integer, ForeignKey("app_users.id"), primary_key=True)
    module_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), unique=True)
```

---

## 5. Service Hooks and Event Patterns

The module doesn't provide built-in event callbacks. Add host-side hooks by wrapping module service calls.

### Pattern: Wrap module services

```python
# Host-owned: app/services/onboarding_service.py
from app.auth_usermanagement.services.tenant_service import create_tenant as auth_create_tenant
from app.models.tenant_profile import TenantProfile

async def onboard_tenant(name: str, user, db, stripe_customer_id: str = None):
    # 1. Module handles auth tenant creation + membership
    tenant = await auth_create_tenant(name=name, user=user, db=db)

    # 2. Host handles domain-specific setup
    db.add(TenantProfile(tenant_id=tenant.id, stripe_customer_id=stripe_customer_id))
    await db.commit()
    return tenant
```

### Pattern: Override routes

Mount your own route **before** the module router to shadow specific endpoints:

```python
# In host main.py — host route takes priority
@app.post("/auth/tenants")
async def create_tenant_with_billing(request: TenantCreateRequest, ...):
    return await onboard_tenant(...)

# Module router mounted after — its /auth/tenants is shadowed
app.include_router(auth_router, prefix="/auth")
```

---

## 6. Scope Architecture

### Three-Layer Hierarchy

```
platform (super_admin only)
  └── account (organization/tenant)
       └── space (sub-grouping within an account)
```

| Layer | What It Represents | Who Lives Here |
|---|---|---|
| **platform** | The entire SaaS instance | Super Admin — manages all accounts |
| **account** | A top-level organizational unit | Account owner and account-level roles |
| **space** | A sub-grouping inside an account | End-user roles operating on data |

### Space Inheritance

When a user accesses a **space**, the system automatically checks their **parent account** membership:

| Account Role | Inherited Space Role |
|---|---|
| `account_owner` | `space_admin` (full access to every space) |
| `account_admin` | `space_member` |
| `account_member` | Configurable via `inheritance.account_member_space_access` |

**Key consequence**: An `account_owner` never needs an explicit space membership — they automatically have `space_admin` in every child space.

### Mapping Steps for a New Application

1. **Platform tier** — god-mode admin(s). Maps to `super_admin`.
2. **Account tier** — highest real-user scope (company/portfolio owner). Maps to `account_owner`.
3. **Space tier** — everyday work scope. Maps to `space_admin`, `space_member`, `space_viewer`.
4. **Update `auth_config.yaml`** — change display names, remove unused roles, add permissions.
5. **No backend code changes required.** Scope resolution reads from the YAML.

---

## 7. Working Examples

### Example A: SaaS Project Management

```yaml
layers:
  account: { enabled: true, display_name: "Company" }
  space:   { enabled: true, display_name: "Project" }
roles:
  account:
    - name: account_owner
      display_name: "Company Owner"
      permissions: [account:delete, account:read, spaces:create, members:manage, members:invite]
  space:
    - name: space_admin
      display_name: "Project Manager"
      permissions: [space:delete, space:configure, space:read, members:manage, data:read, data:write]
    - name: space_member
      display_name: "Contributor"
      permissions: [space:read, data:read, data:write]
```

### Example B: Consulting Platform (TrustOS)

```yaml
layers:
  account: { enabled: true, display_name: "Portfolio" }
  space:   { enabled: true, display_name: "Organization" }
roles:
  account:
    - name: account_owner
      display_name: "Consultant"
      permissions: [account:delete, account:read, spaces:create, members:manage, members:invite]
  space:
    - name: space_admin
      display_name: "Org Admin"
      permissions: [space:delete, space:configure, space:read, members:manage, data:read, data:write]
    - name: space_viewer
      display_name: "Viewer"
      permissions: [space:read, data:read]
```

### Example C: Simple Team App (no sub-grouping)

```yaml
layers:
  account: { enabled: true, display_name: "Team" }
  space:   { enabled: false }
```

---

## 8. Frontend Integration Details

### What ships to the host app

Only `frontend/src/auth_usermanagement/` ships to your host. Everything else (`App.jsx`, `main.jsx`, `mockapp/`, `mockup/`) is a demo sandbox.

### Styling

All components use inline styles. Override with `className` props or replace components entirely. The module has zero CSS dependencies.

### Auth mode behavior

| Mode | Login UX | Logout UX |
|------|----------|-----------|
| `hosted_ui` | Redirect to Cognito → redirect back with code | Redirect to Cognito logout URL |
| `custom_ui` | In-app form → POST /auth/custom/login | Clear local state + revoke sessions (no redirect) |

Set `VITE_AUTH_MODE=custom_ui` in frontend `.env` to match the backend.

### Role compatibility

The `useRole()` hook and `ROLE_PERMISSIONS` map recognize both legacy role names (`owner`, `admin`, `member`) and v3.0 names (`account_owner`, `account_admin`, `account_member`) for backward compatibility.

---

## 9. API Versioning

The module's route prefix is configurable:

```env
AUTH_API_PREFIX=/v1/auth
```

All endpoints serve under `/v1/auth/*`. Update the frontend to match:

```env
VITE_AUTH_API_BASE_PATH=/v1/auth
```

---

## 10. Suspended-User JWT Behavior

When a user is suspended via `PATCH /users/{id}/suspend`:

1. `is_active` flag set to `false` in the database
2. `AdminUserGlobalSignOut` revokes their Cognito refresh tokens
3. Existing access token (JWT) remains valid until natural expiry (~1 hour)

**Mitigation**: Every protected endpoint calls `get_current_user()`, which checks `is_active` against the DB. A suspended user receives `401 Account suspended` on any API call.

---

## 11. Host Integration Contract

| Component | Host Owns | Module Owns |
|---|---|---|
| Database engine/session/Base | ✅ | imports from host |
| `DATABASE_URL` | ✅ | — |
| CORS configuration | ✅ | — |
| Alembic execution | ✅ | schema definitions |
| Cognito settings | — | ✅ |
| SES settings | — | ✅ |
| `auth_config.yaml` | — | ✅ |
| All models | — | ✅ |
| All routes | — | ✅ (host sets prefix) |
| Middleware logic | — | ✅ (host registers) |
| Permission guards | — | ✅ |
| JWT verification | — | ✅ |

### Quick Reference: What to Change vs What to Leave Alone

| Task | Where | Inside Module? |
|------|-------|---------------|
| Rename "Tenant" → "Company" | `auth_config.yaml` display_name | YAML only |
| Add/remove permissions | `auth_config.yaml` role permissions | YAML only |
| Add `logo_url` to tenant | Host `TenantProfile` table | No |
| Link domain data to tenant | Host FK → `tenants.id` | No |
| Custom tenant creation logic | Host wrapper around `create_tenant()` | No |
| Disable spaces | `auth_config.yaml` `space.enabled: false` | YAML only |
