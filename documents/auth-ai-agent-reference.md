# AI Agent Reference — ferrouslabs-auth

> Machine-readable reference for AI coding agents working with this module.
> Every section is self-contained with exact file paths, function signatures, and behavioral rules.

---

## 1. System Identity

- **Module**: `auth_usermanagement` — reusable FastAPI auth + multi-tenancy + RBAC module
- **Version**: 1.0 (three-layer scope architecture: platform / account / space)
- **Runtime**: Fully async (AsyncSession, create_async_engine, asyncpg)
- **Auth Provider**: AWS Cognito (PKCE OAuth2 + JWT)
- **Database**: PostgreSQL via asyncpg (production), SQLite via aiosqlite (tests)
- **ORM**: SQLAlchemy 2.0 async
- **Permission Model**: YAML-driven roles → resolved permission strings
- **Frontend**: React (hooks + context), Vite bundler
- **Tests**: 601 backend (SQLite, 95% coverage) + 57 frontend

---

## 2. Project Structure

```
backend/
├── app/
│   ├── config.py                        # Host settings (CORS, env)
│   ├── database.py                      # Host DB: engine, AsyncSessionLocal, Base, get_db()
│   ├── main.py                          # FastAPI app, middleware registration, router mount
│   └── auth_usermanagement/
│       ├── __init__.py
│       ├── auth_config.yaml             # Role + permission definitions (v3.0)
│       ├── config.py                    # Module settings (Cognito, SES, prefixes)
│       ├── database.py                  # Bridge: re-exports host DB objects via relative imports
│       ├── logging_config.py            # JSON structured logging
│       ├── api/
│       │   ├── __init__.py              # Router composition (includes all sub-routers)
│       │   ├── auth_routes.py           # /sync, /debug-token (AUTH_DEBUG=1 only), /me
│       │   ├── config_routes.py         # /config/roles, /config/permissions
│       │   ├── custom_ui_routes.py      # /custom/* (AUTH_MODE=custom_ui only)
│       │   ├── invitation_routes.py     # /invite, /invites/accept, /invites/{token}
│       │   ├── permission_demo_routes.py
│       │   ├── platform_tenant_routes.py
│       │   ├── platform_user_routes.py
│       │   ├── refresh_token_routes.py  # /token/refresh, /cookie/store-refresh
│       │   ├── route_helpers.py
│       │   ├── session_routes.py
│       │   ├── space_routes.py
│       │   ├── tenant_routes.py
│       │   └── tenant_user_routes.py
│       ├── models/
│       │   ├── __init__.py              # Exports all models
│       │   ├── audit_event.py           # AuditEvent
│       │   ├── invitation.py            # Invitation
│       │   ├── membership.py            # Membership (multi-scope)
│       │   ├── permission_grant.py      # PermissionGrant
│       │   ├── rate_limit_hit.py        # RateLimitHit
│       │   ├── refresh_token.py         # RefreshTokenStore
│       │   ├── role_definition.py       # RoleDefinition
│       │   ├── session.py               # Session (device tracking)
│       │   ├── space.py                 # Space (sub-tenant)
│       │   ├── tenant.py               # Tenant (organization)
│       │   └── user.py                  # User (Cognito-linked)
│       ├── schemas/
│       │   ├── __init__.py
│       │   ├── invitation.py
│       │   ├── session.py
│       │   ├── space.py
│       │   ├── tenant.py
│       │   ├── token.py                 # TokenPayload (JWT claims)
│       │   └── user_management.py
│       ├── security/
│       │   ├── __init__.py              # Public exports
│       │   ├── dependencies.py          # get_current_user, get_scope_context
│       │   ├── guards.py               # Permission guards → ScopeContext
│       │   ├── jwt_verifier.py          # JWKS cache + RS256 verification (eager asyncio.Lock, atomic snapshot)
│       │   ├── rate_limit_middleware.py
│       │   ├── scope_context.py         # ScopeContext dataclass (v3.0)
│       │   ├── security_headers_middleware.py
│       │   ├── tenant_context.py        # TenantContext (legacy compat)
│       │   └── tenant_middleware.py
│       └── services/
│           ├── __init__.py
│           ├── audit_service.py
│           ├── auth_config_loader.py
│           ├── cleanup_service.py
│           ├── cognito_admin_service.py
│           ├── cookie_token_service.py
│           ├── email_service.py
│           ├── invitation_service.py
│           ├── rate_limiter_service.py
│           ├── session_service.py
│           ├── space_service.py
│           ├── tenant_service.py
│           ├── user_management_service.py
│           └── user_service.py
├── alembic/
│   ├── env.py
│   └── versions/                        # 18 migration files
├── tests/
│   ├── conftest.py                      # SQLite async in-memory fixtures
│   └── test_*.py                        # 601 tests across ~45 files
frontend/
├── src/
│   ├── App.jsx                          # DEMO ONLY — do NOT ship to host
│   ├── main.jsx                         # DEMO ONLY
│   └── auth_usermanagement/             # ✅ SHIP THIS FOLDER to host app
│       ├── index.js                     # Public exports
│       ├── config.js                    # Env-driven config
│       ├── constants/                   # permissions.js
│       ├── components/                  # UI components (all inline styles)
│       ├── context/                     # AuthProvider
│       ├── hooks/                       # useAuth, useCurrentUser, useTenant, useRole, useSpace
│       ├── pages/                       # AdminDashboard
│       ├── services/                    # authApi, cognitoClient, customAuthApi
│       └── utils/                       # errorHandling.js
```

---

## 3. Data Model

### Tables and Key Columns

| Table | Primary Key | Key Columns | Relationships |
|---|---|---|---|
| `users` | `id` (UUID) | `cognito_sub`, `email`, `name`, `is_platform_admin`, `is_active`, `suspended_at` | → memberships, sessions, invitations |
| `tenants` | `id` (UUID) | `name`, `plan`, `status` | ← memberships, spaces |
| `memberships` | `id` (UUID) | `user_id`, `scope_type`, `scope_id`, `role_name`, `status`, `granted_by` | → user, tenant (viewonly) |
| `invitations` | `id` (UUID) | `token_hash`, `email`, `target_scope_type`, `target_scope_id`, `target_role_name`, `expires_at`, `accepted_at`, `revoked_at`, `created_by` | → creator |
| `sessions` | `id` (UUID) | `user_id`, `refresh_token_hash`, `user_agent`, `ip_address`, `device_info`, `expires_at`, `revoked_at` | → user |
| `refresh_token_store` | `id` (UUID) | `cookie_key`, `refresh_token`, `expires_at` | — |
| `spaces` | `id` (UUID) | `name`, `account_id`, `status` | ← memberships |
| `role_definitions` | `id` (UUID) | `role_name`, `layer`, `display_name`, `permissions` (JSON) | — |
| `permission_grants` | `id` (UUID) | `membership_id`, `permission` | → membership |
| `audit_events` | `id` (UUID) | `action`, `actor_user_id`, `tenant_id`, `target_type`, `target_id`, `metadata_json`, `ip_address`, `created_at` | — |
| `rate_limit_hits` | `id` (UUID) | `key`, `hit_at` | — |

### Key Constraints

- `memberships`: `UNIQUE(user_id, role_name, scope_type, scope_id)`
- `users`: `UNIQUE(cognito_sub)`, `UNIQUE(email)`
- `memberships.scope_type`: `"platform"`, `"account"`, `"space"`
- `memberships.status`: `"active"`, `"removed"`, `"suspended"`

---

## 4. Scope and Permission System

### Three-Layer Hierarchy

```
platform (super_admin only)
  └── account (organization/tenant)
       └── space (sub-grouping within an account)
```

### Permission Resolution Flow

```
Request headers (X-Scope-Type + X-Scope-ID)
  → get_scope_context() dependency
    → Query memberships WHERE user_id + scope_type + scope_id + status=active
      → Collect role_names
        → For each role: auth_config.permissions_for_role(role_name) → set[str]
          → Union all → resolved_permissions
            → Guard checks: has_permission("members:manage") → bool
```

### auth_config.yaml Structure

```yaml
version: "3.0"
layers:
  account: { enabled: true, display_name: "Account" }
  space:   { enabled: true, display_name: "Space" }
inheritance:
  account_member_space_access: none  # none | space_viewer | space_member
roles:
  platform:
    - name: super_admin
      permissions: [platform:configure, accounts:manage, users:suspend]
  account:
    - name: account_owner
      permissions: [account:delete, account:read, spaces:create, members:manage, members:invite]
    - name: account_admin
      permissions: [account:read, spaces:create, members:invite]
    - name: account_member
      permissions: [account:read]
  space:
    - name: space_admin
      permissions: [space:delete, space:configure, space:read, members:manage, members:invite, data:read, data:write]
    - name: space_member
      permissions: [space:read, data:read, data:write]
    - name: space_viewer
      permissions: [space:read, data:read]
```

### Permission Vocabulary

```
platform:configure, accounts:manage, users:suspend,
account:delete, account:read, spaces:create, space:delete,
space:configure, space:read, members:manage, members:invite,
data:read, data:write
```

Custom permissions allowed (any `noun:verb` format, validated by regex `^[a-z_]+:[a-z_]+$`).

### Space Inheritance

When `scope_type=space`, checks parent account membership:
- `account_owner` → inherits `space_admin`
- `account_admin` → inherits `space_admin`
- `account_member` → inherits value of `inheritance.account_member_space_access` (default: `none`)

Implemented in `security/dependencies.py → _resolve_space_inheritance()`.

---

## 4a. Scope Mapping Guide

The three layers are abstract containers. Every host app relabels them via `auth_config.yaml`. No code changes needed.

| Layer | What It Represents | Who Lives Here |
|---|---|---|
| **platform** | Entire SaaS instance | Super Admin |
| **account** | Top-level org unit | Account owner + account-level roles |
| **space** | Sub-grouping inside an account | End-user roles |

### Mapping Steps

1. **Platform tier** → `super_admin` (god-mode)
2. **Account tier** → highest real-user scope (`account_owner`)
3. **Space tier** → everyday work scope (`space_admin`, `space_member`, `space_viewer`)
4. Update `auth_config.yaml` display names and permissions
5. No backend code changes required

### Two-Layer Apps

```yaml
layers:
  account: { enabled: true, display_name: "Company" }
  space:   { enabled: false }
```

---

## 5. Request Lifecycle

```
1. Client sends: Authorization: Bearer <jwt>, X-Scope-Type, X-Scope-ID

2. SecurityHeadersMiddleware — CSP, X-Frame-Options, etc.

3. RateLimitMiddleware — IP:path rate limits (30 req/60s)

4. TenantContextMiddleware — header validation (no DB access)
   Skips: /health, /sync, /debug-token, /me, /tenants, /config/*, /custom/*

5. Route handler:
   a. get_current_user() → verify JWT → load User → check is_active
   b. get_scope_context() → parse headers → query memberships → resolve permissions
   c. Guards: require_permission("members:invite")(ctx) → 403 if missing

6. Service layer → async DB operations

7. Response through middleware stack (reverse)
```

---

## 6. Service Reference

All service functions are `async def` and accept `AsyncSession` (parameter named `db`).

### user_service.py

```python
async def sync_user_from_cognito(token_payload: TokenPayload, db: AsyncSession) -> User
async def get_user_by_cognito_sub(cognito_sub: str, db: AsyncSession) -> Optional[User]
async def get_user_by_id(user_id: UUID, db: AsyncSession) -> Optional[User]
async def get_user_by_email(email: str, db: AsyncSession) -> Optional[User]
async def suspend_user(user_id: UUID, db: AsyncSession) -> User
async def unsuspend_user(user_id: UUID, db: AsyncSession) -> User
async def promote_to_platform_admin(user_id: UUID, db: AsyncSession) -> User
async def demote_from_platform_admin(user_id: UUID, db: AsyncSession) -> User
async def delete_user(user_id: UUID, db: AsyncSession) -> dict
```

### tenant_service.py

```python
async def create_tenant(name: str, user: User, db: AsyncSession, plan: str = "free") -> Tenant
async def get_tenant_by_id(tenant_id: UUID, db: AsyncSession) -> Optional[Tenant]
async def get_user_tenants(user_id: UUID, db: AsyncSession) -> List[dict]
async def get_user_tenant_role(user_id: UUID, tenant_id: UUID, db: AsyncSession) -> Optional[str]
async def list_platform_tenants(db: AsyncSession) -> List[dict]
async def verify_user_tenant_access(user_id: UUID, tenant_id: UUID, db: AsyncSession) -> bool
async def suspend_tenant(tenant_id: UUID, db: AsyncSession) -> Tenant
async def unsuspend_tenant(tenant_id: UUID, db: AsyncSession) -> Tenant
async def update_tenant(tenant_id: UUID, db: AsyncSession, *, name=None, plan=None) -> Tenant
async def delete_tenant(tenant_id: UUID, db: AsyncSession) -> dict
```

### invitation_service.py

```python
async def create_invitation(db, tenant_id, email, role, created_by, expires_in_days=2,
    target_scope_type=None, target_scope_id=None, target_role_name=None) -> tuple[Invitation, str]
async def get_invitation_by_token(db: AsyncSession, token: str) -> Invitation | None
async def accept_invitation(db: AsyncSession, invitation: Invitation, user: User) -> Membership
async def get_tenant_invitation_by_token(db, tenant_id, token) -> Invitation | None
async def get_invitation_by_id(db, tenant_id, invitation_id) -> Invitation | None
async def resend_invitation(db, invitation, expires_in_days=2) -> tuple[Invitation, str]
async def revoke_invitation(db, invitation) -> Invitation
async def list_tenant_invitations(db, tenant_id, *, status_filter=None) -> list[dict]
```

### session_service.py

```python
async def create_user_session(db, user_id, refresh_token, *, user_agent=None, ip_address=None, device_info=None, expires_at=None) -> AuthSession
async def list_user_sessions(db, user_id, *, include_revoked=False, limit=50) -> list[AuthSession]
async def validate_refresh_session(db, user_id, session_id, refresh_token) -> AuthSession | None
async def rotate_user_session(db, user_id, session_id, old_refresh_token, new_refresh_token, **kwargs) -> AuthSession | None
async def revoke_user_session(db, user_id, session_id) -> AuthSession | None
async def revoke_all_user_sessions(db, user_id, except_session_id=None) -> int
```

### space_service.py

```python
async def create_space(db, name, account_id, creator_user_id) -> Space
async def list_user_spaces(db, user_id) -> list[Space]
async def list_account_spaces(db, account_id) -> list[Space]
async def suspend_space(db, space_id) -> Space
async def unsuspend_space(db, space_id) -> Space
async def get_space_by_id(db, space_id) -> Space | None
async def update_space(db, space_id, *, name=None) -> Space
```

### user_management_service.py

```python
async def list_tenant_users(db, tenant_id, *, role=None, status_filter=None) -> list[dict]
async def list_platform_users(db, *, role=None) -> list[dict]
async def update_user_role(db, tenant_id, user_id, new_role, actor_role, actor_is_platform_admin=False) -> Membership | None
async def remove_user_from_tenant(db, tenant_id, user_id) -> Membership | None
async def reactivate_user_in_tenant(db, tenant_id, user_id) -> Membership | None
```

### cookie_token_service.py

```python
async def store_refresh_token(db, refresh_token) -> str  # returns cookie_key
async def get_refresh_token(db, cookie_key) -> str | None
async def rotate_refresh_token(db, cookie_key, new_refresh_token) -> str
async def revoke_refresh_token(db, cookie_key) -> None
def set_refresh_cookie(response, cookie_key, *, secure=True) -> None
def clear_refresh_cookie(response, *, secure=True) -> None
async def call_cognito_refresh(refresh_token, cognito_domain, client_id) -> dict
```

### cognito_admin_service.py

```python
# Custom UI (AUTH_MODE=custom_ui) — all use asyncio.to_thread for boto3 calls
async def create_invited_cognito_user(email: str) -> dict
async def initiate_auth(email: str, password: str) -> dict
async def respond_to_new_password_challenge(email: str, new_password: str, session: str) -> dict
async def sign_up_user(email: str, password: str) -> dict
async def confirm_sign_up(email: str, confirmation_code: str) -> dict
async def resend_confirmation_code(email: str) -> dict
async def forgot_password(email: str) -> dict
async def confirm_forgot_password(email: str, code: str, new_password: str) -> dict

# Admin operations (platform admin)
async def admin_delete_user(email: str) -> dict
async def admin_disable_user(email: str) -> dict
async def admin_enable_user(email: str) -> dict
async def admin_get_user(email: str) -> dict
async def admin_reset_user_password(email: str) -> dict
```

### Other Services

```python
# audit_service.py
async def log_audit_event(event: str, actor_user_id=None, db=None, **details) -> None

# auth_config_loader.py
def get_auth_config() -> AuthConfig       # Cached singleton (sync — YAML file read)
def reset_auth_config() -> None           # Clear cache (tests only)
# AuthConfig.permissions_for_role(role_name) -> set[str]
# AuthConfig.is_layer_enabled(layer) -> bool

# rate_limiter_service.py
def create_rate_limiter(db_factory=None) -> RateLimiter
# RateLimiter.is_rate_limited(key, limit, window_seconds) -> bool

# cleanup_service.py
async def run_cleanup(db, invitation_days=30, rate_limit_hours=24, audit_retention_days=365) -> dict

# email_service.py
async def send_invitation_email(to_email, invite_url, tenant_name) -> EmailSendResult
```

---

## 7. Security Dependencies

```python
# Import from: app.auth_usermanagement.security

get_current_user              # Depends → User (401 if invalid JWT, 404 if not synced)
get_current_user_optional     # Depends → User | None
get_scope_context             # Depends → ScopeContext (v3.0, resolves permissions)

# Guards (all depend on get_scope_context, return ScopeContext):
require_permission(perm: str)
require_any_permission(perms: list[str])
require_all_permissions(perms: list[str])
require_super_admin

# JWT verification (async):
verify_token_async(token: str) -> dict  # Validates RS256 JWT against Cognito JWKS

# DEPRECATED (remove after 2026-05-20):
require_role, require_min_role, require_owner, require_admin, require_member, require_viewer
get_tenant_context  # → use get_scope_context
```

### Guard Usage Pattern

```python
from app.auth_usermanagement.security import require_permission, get_current_user
from app.database import get_db

@router.delete("/tenants/{tenant_id}/users/{user_id}")
async def remove_user(
    tenant_id: UUID,
    user_id: UUID,
    ctx: ScopeContext = Depends(require_permission("members:manage")),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    ...
```

---

## 8. Key Invariants

1. **Host owns DB runtime**: `engine`, `AsyncSessionLocal`, `Base`, `get_db()` live in `app/database.py`. Never create these inside `auth_usermanagement/`.
2. **Module uses relative imports for DB**: All files import through `auth_usermanagement/database.py` bridge. Enforced by `test_db_runtime_guardrails.py`.
3. **No SessionLocal() in middleware**: Middleware does header validation only. DB access in dependency path.
4. **Module does not own DATABASE_URL**: Host's `.env` and `config.py` control connection string.
5. **Membership uses scope columns**: `scope_type` + `scope_id`. No legacy `tenant_id`/`role`.
6. **Invitation tokens are hashed**: `sha256(raw_token)` in DB. Raw token returned only from `create_invitation()`.
7. **Platform admin bypasses permissions**: `ScopeContext.is_super_admin=True` → `has_permission()` always `True`.
8. **RLS requires PostgreSQL**: SQLite tests skip RLS policies.
9. **Membership status filtering**: Always filter `status="active"`.
10. **Last owner protection**: Cannot remove/demote the last `account_owner`.
11. **Owner role restriction**: `update_membership_role()` rejects `account_owner` assignment. Ownership requires dedicated transfer.
12. **Cognito sign-out on suspension**: `suspend_user()` calls `AdminUserGlobalSignOut`.
13. **JWKS cache**: 1-hour TTL, eager asyncio.Lock, atomic snapshot tuple, single-retry key rotation.
14. **Debug token gated**: `/debug-token` returns 404 unless `AUTH_DEBUG=1` env var is set.
15. **Pool health**: Database engine uses `pool_pre_ping=True, pool_recycle=3600`.

---

## 9. Environment Variables

### Host-Owned

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `postgresql+asyncpg://...` | Async database connection string |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:3000,http://localhost:5173` | CORS whitelist |

### Module-Owned

| Variable | Default | Purpose |
|---|---|---|
| `COGNITO_REGION` | `eu-west-1` | AWS Cognito region |
| `COGNITO_USER_POOL_ID` | (required) | Cognito user pool |
| `COGNITO_CLIENT_ID` | (required) | Cognito app client |
| `COGNITO_DOMAIN` | (required) | Hosted UI domain |
| `SES_REGION` | (optional) | AWS SES region |
| `SES_SENDER_EMAIL` | (optional) | From address for emails |
| `FRONTEND_URL` | `http://localhost:5173` | Invitation link base |
| `COOKIE_SECURE` | `true` | HTTPS-only cookies |
| `AUTH_API_PREFIX` | `/auth` | Route mount point |
| `AUTH_NAMESPACE` | `authum` | Cookie name prefix |
| `AUTH_CONFIG_PATH` | `<module>/auth_config.yaml` | YAML config location |
| `AUTH_MODE` | `hosted_ui` | `hosted_ui` or `custom_ui` |
| `AUTH_DEBUG` | (unset) | Set to `1` to enable `/debug-token` |

### Frontend (Vite)

| Variable | Purpose |
|---|---|
| `VITE_API_BASE_URL` | Backend URL |
| `VITE_COGNITO_DOMAIN` | Cognito hosted UI |
| `VITE_COGNITO_CLIENT_ID` | App client ID |
| `VITE_COGNITO_REDIRECT_URI` | OAuth callback URL |
| `VITE_AUTH_MODE` | `hosted_ui` (default) or `custom_ui` |

---

## 10. API Endpoints

All prefixed with `AUTH_API_PREFIX` (default: `/auth`).

### Public (no scope headers)

| Method | Path | Purpose |
|---|---|---|
| POST | `/sync` | Sync Cognito JWT → DB user |
| GET | `/me` | Current user profile |
| GET | `/debug-token` | JWT inspection (AUTH_DEBUG=1 only) |
| POST | `/tenants` | Create tenant (auto-owner) |
| GET | `/tenants/my` | List user's tenants |
| GET | `/tenants/{id}` | Tenant detail |
| PATCH | `/tenants/{id}` | Update tenant |
| GET | `/tenants/{id}/invitations` | List tenant invitations |
| POST | `/tenants/{id}/invitations/bulk` | Bulk create invitations (≤50) |
| GET | `/me/memberships` | All memberships for authenticated user |
| POST | `/invites/accept` | Accept invitation by token |
| GET | `/invites/{token}` | Preview invitation (no auth) |
| POST | `/token/refresh` | Refresh access token via cookie |
| POST | `/cookie/store-refresh` | Store refresh token as httpOnly cookie |
| GET | `/config/roles` | Configured roles |
| GET | `/config/permissions` | Configured permissions |

### Custom UI (AUTH_MODE=custom_ui only)

| Method | Path | Purpose |
|---|---|---|
| POST | `/custom/login` | Email + password login |
| POST | `/custom/signup` | Self-service registration |
| POST | `/custom/confirm` | Confirm email |
| POST | `/custom/set-password` | NEW_PASSWORD_REQUIRED challenge |
| POST | `/custom/resend-code` | Resend verification code |
| POST | `/custom/forgot-password` | Request reset code |
| POST | `/custom/confirm-forgot-password` | Reset password |

### Account-Scoped

| Method | Path | Guard | Purpose |
|---|---|---|---|
| GET | `/tenants/{id}/users` | `account:read` | List members |
| PATCH | `/tenants/{id}/users/{uid}/role` | `members:manage` | Change role |
| DELETE | `/tenants/{id}/users/{uid}` | `members:manage` | Remove member |
| PATCH | `/tenants/{id}/users/{uid}/deactivate` | `members:manage` | Deactivate |
| PATCH | `/tenants/{id}/users/{uid}/reactivate` | `members:manage` | Reactivate |
| POST | `/invite` | `members:invite` | Send invitation |
| POST | `/tenants/{id}/invites/{token}/resend` | `members:invite` | Resend by token |
| POST | `/tenants/{id}/invitations/{id}/resend` | `members:invite` | Resend by ID |
| DELETE | `/tenants/{id}/invites/{token}` | `members:invite` | Revoke invitation |
| GET | `/sessions` | — | List sessions |
| DELETE | `/sessions/{id}` | — | Revoke session |
| POST | `/spaces` | `spaces:create` | Create space |
| GET | `/spaces/my` | `account:read` | List spaces |
| GET | `/spaces/{id}` | `account:read` | Space detail |
| PATCH | `/spaces/{id}` | `spaces:create` | Update space |

### Platform-Scoped (platform admin only)

| Method | Path | Purpose |
|---|---|---|
| GET | `/platform/tenants` | List all tenants |
| PATCH | `/platform/tenants/{id}/suspend` | Suspend tenant |
| PATCH | `/platform/tenants/{id}/unsuspend` | Unsuspend tenant |
| DELETE | `/platform/tenants/{id}` | Delete tenant |
| GET | `/platform/invitations/failed` | Failed invitations |
| GET | `/platform/users` | List all users |
| GET | `/platform/users/{id}` | User detail with memberships |
| PATCH | `/users/{id}/suspend` | Suspend user |
| PATCH | `/users/{id}/unsuspend` | Unsuspend user |
| PATCH | `/platform/users/{id}/promote` | Promote to platform admin |
| PATCH | `/platform/users/{id}/demote` | Demote from platform admin |
| DELETE | `/platform/users/{id}` | Delete user (Cognito + DB) |
| POST | `/platform/users/{id}/cognito/disable` | Disable Cognito sign-in |
| POST | `/platform/users/{id}/cognito/enable` | Enable Cognito sign-in |
| GET | `/platform/users/{id}/cognito` | Cognito user status |
| POST | `/platform/users/{id}/cognito/reset-password` | Force password reset |
| GET | `/platform/audit-events` | Query audit events |
| POST | `/platform/cleanup` | Trigger cleanup |

---

## 11. Test Commands

```bash
# Standard unit tests (SQLite async, fast)
cd backend
pytest -q tests

# PostgreSQL RLS verification
RUN_POSTGRES_RLS_TESTS=1 DATABASE_URL=postgresql+asyncpg://user:pass@localhost:5432/testdb pytest -q tests/test_row_level_security.py

# Real Cognito integration
RUN_COGNITO_TESTS=1 pytest -q tests/test_cognito_integration.py

# Specific file
pytest -q tests/test_invitation_service.py

# Verbose
pytest -v tests/test_guards.py -s
```

### Async Test Fixture Pattern

```python
@pytest_asyncio.fixture
async def db_session():
    from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
    from sqlalchemy.orm import sessionmaker
    from app.database import Base

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with async_session() as session:
        yield session
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()
```

---

## 12. Common Modification Patterns

### Adding a New Permission

1. Add to `auth_config.yaml` under the appropriate role
2. Use: `require_permission("your:permission")`
3. No migration needed

### Adding a New Role

1. Add to `auth_config.yaml` under the appropriate layer
2. Run seed migration if using `role_definitions` table

### Adding a New API Endpoint

1. Add route to appropriate `api/*.py` file
2. Include `Depends(require_permission("..."))` guard
3. Include `Depends(get_db)` for `AsyncSession`
4. All route handlers must be `async def`

### Adding a New Model

1. Create model in `models/`, import `Base` from `..database`
2. Export from `models/__init__.py`
3. Import in `alembic/env.py`
4. Generate: `alembic revision --autogenerate -m "description"`
5. Run: `alembic upgrade head`

### Adding a New Service Function

1. Add to appropriate `services/*.py` file
2. Signature: `async def function_name(db: AsyncSession, ...) -> ReturnType`
3. DB sessions always from caller — never create sessions inside services

---

## 13. Alembic Migration Chain

```
d3494139f54d  ← create_auth_tables
    ↓
2a9b67c1d3ef  ← add_invitation_revoked_at
    ↓
6c5d7e4f8a2b  ← add_token_hash_to_invitations
    ↓
9f2e1c7a4b3d  ← add_audit_events_table
    ↓
5b3c4d2e8f9a  ← add_rate_limit_hits_table
    ↓
7a454a9250b1  ← add_user_suspension_fields
    ↓
8c5f69f3b5d1  ← add_session_metadata_fields
    ↓
f1c2d3e4a5b6  ← add_refresh_token_store_table
    ↓
0eec64567dac  ← enable_row_level_security
    ↓
4f2a1e9c7b10  ← force_rls_on_tenant_tables
    ↓
a1b2c3d4e5f6  ← add_role_definitions_and_permission_grants
    ↓
f6a7b8c9d0e1  ← seed_role_definitions
    ↓
b2c3d4e5f6a7  ← add_spaces_table
    ↓
c3d4e5f6a7b8  ← replace_memberships_schema
    ↓
e5f6a7b8c9d0  ← backfill_memberships_scope
    ↓
d4e5f6a7b8c9  ← extend_invitations_scope
    ↓
a7b8c9d0e1f2  ← update_rls_for_scope
    ↓
b1c2d3e4f5a6  ← drop_legacy_columns (HEAD)
```

---

## 14. Frontend Module Exports

```javascript
// from 'auth_usermanagement/index.js'

// Context & Hooks
AuthProvider, useAuth, useCurrentUser, useTenant, useRole, useSpace

// Components
LoginForm, CustomLoginForm, CustomSignupForm, ForgotPasswordForm,
InviteSetPassword, ProtectedRoute, TenantSwitcher, RoleSelector,
InviteUserModal, UserList, SessionPanel, AcceptInvitation,
ToastProvider, AdminDashboard

// Services
authApi, cognitoClient, customAuthApi

// Config
AUTH_CONFIG
```

---

## 15. Deprecated Items (Remove After 2026-05-20)

| Item | Replacement |
|---|---|
| `require_role()` | `require_permission()` |
| `require_min_role()` | `require_permission()` |
| `require_owner` | `require_permission("account:delete")` |
| `require_admin` | `require_permission("members:manage")` |
| `require_member` | `require_permission("data:write")` |
| `require_viewer` | `require_permission("data:read")` |
| `check_permission()` | `ScopeContext.has_permission()` |
| `TenantContext` / `get_tenant_context` | `ScopeContext` / `get_scope_context()` |
