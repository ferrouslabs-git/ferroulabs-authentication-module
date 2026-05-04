# Developer Quickstart — Integrating ferrouslabs-auth

> **Audience:** Developers building the host application in a separate repository.
> The auth module is consumed as a git submodule (or copy). It never owns the database connection, Alembic runner, or root-level settings — your host app does.

---

## Table of Contents

1. [Architecture Overview](#1-architecture-overview)
2. [Runtime Contract — Async-Only](#2-runtime-contract--async-only)
3. [Installation](#3-installation)
4. [Database Bridge — The One Rule](#4-database-bridge--the-one-rule)
5. [Host Settings](#5-host-settings)
6. [Mount the API Router](#6-mount-the-api-router)
7. [Environment Variables](#7-environment-variables)
8. [Roles and Permissions](#8-roles-and-permissions)
9. [Run Migrations](#9-run-migrations)
10. [Frontend Wiring](#10-frontend-wiring)
11. [Phase 1 Verification Checklist](#11-phase-1-verification-checklist)
12. [Cleanup Job Setup](#12-cleanup-job-setup)
13. [Docker Local Development](#13-docker-local-development)
14. [Architectural Rules (Do Not Break)](#17-architectural-rules-do-not-break)

---

## 1. Architecture Overview

```
┌─────────────────────────────────────────────────────────┐
│                   YOUR HOST APP                          │
│                                                          │
│  main.py ─── FastAPI app                                 │
│  app/database.py ─── engine, AsyncSessionLocal, Base     │
│  alembic.ini ─── runs ALL migrations (host + auth)       │
│                                                          │
│  ┌───────────────────────────────────────────┐           │
│  │     app/auth_usermanagement/ (MODULE)     │           │
│  │                                           │           │
│  │  database.py ← imports from app.database  │           │
│  │  config.py   ← AUTH_* env vars only       │           │
│  │  api/        ← FastAPI routes             │           │
│  │  models/     ← SQLAlchemy ORM             │           │
│  │  schemas/    ← Pydantic v2                │           │
│  │  services/   ← Async business logic       │           │
│  │  security/   ← JWT, guards, middleware    │           │
│  └───────────────────────────────────────────┘           │
│                                                          │
│  Cognito ←→ JWT ←→ /auth/* endpoints                    │
└─────────────────────────────────────────────────────────┘
```

**Key principle:** The auth module is a _guest_ inside your FastAPI app. It borrows your database session, your Alembic runner, and your CORS config. It never creates its own.

---

## 2. Runtime Contract — Async-Only

> **This is the single biggest integration decision. Read before writing any code.**

The auth module is **async-only**. There is no sync compatibility shim.

### What this means for your host app

| Symbol | Required Type | Your host must use |
|--------|--------------|-------------------|
| `engine` | `AsyncEngine` | `create_async_engine()` |
| `AsyncSessionLocal` | `async_sessionmaker` | `async_sessionmaker(class_=AsyncSession)` |
| `Base` | `DeclarativeBase` | Standard SQLAlchemy `declarative_base()` |
| `get_db` | `async def` generator | `async def get_db(): async with AsyncSessionLocal() as s: yield s` |

Every service function signature is `async def some_service(db: AsyncSession, ...)`.

### If your host currently uses sync SQLAlchemy

You **must** migrate your host's `app/database.py` to async before integrating:

```python
# BEFORE (sync — will NOT work)
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session

engine = create_engine("postgresql://...")
SessionLocal = sessionmaker(bind=engine)

# AFTER (async — required)
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

engine = create_async_engine("postgresql+asyncpg://...")
AsyncSessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
```

Key changes:
- `psycopg2` → `asyncpg` (connection driver)
- `postgresql://` → `postgresql+asyncpg://` (URL scheme)
- `Session` → `AsyncSession` in all type hints
- All `db.query(...)` calls become `await db.execute(select(...))`
- All service functions must be `async def`

---

## 3. Installation

### Option A — Git Submodule (recommended)

```bash
cd your-host-repo
git submodule add https://github.com/ferrouslabs/ferrouslabs-auth-system.git vendor/ferrouslabs-auth-system
git submodule update --init --recursive
```

Then create symlinks into your host tree:

**macOS / Linux:**

```bash
# Backend
cd backend/app
ln -s ../../vendor/ferrouslabs-auth-system/backend/app/auth_usermanagement auth_usermanagement

# Frontend
cd ../../frontend/src
ln -s ../../vendor/ferrouslabs-auth-system/frontend/src/auth_usermanagement auth_usermanagement
```

**Windows (elevated PowerShell or Developer Mode):**

```powershell
# Backend
cd backend\app
New-Item -ItemType SymbolicLink -Path auth_usermanagement -Target ..\..\vendor\ferrouslabs-auth-system\backend\app\auth_usermanagement

# Frontend
cd ..\..\frontend\src
New-Item -ItemType SymbolicLink -Path auth_usermanagement -Target ..\..\vendor\ferrouslabs-auth-system\frontend\src\auth_usermanagement
```

Or use directory junctions (no elevation needed):

```powershell
cmd /c mklink /J backend\app\auth_usermanagement vendor\ferrouslabs-auth-system\backend\app\auth_usermanagement
cmd /c mklink /J frontend\src\auth_usermanagement vendor\ferrouslabs-auth-system\frontend\src\auth_usermanagement
```

### Option B — Copy into Monorepo

Copy these folders into your project:

```
ferrouslabs-auth-system/backend/app/auth_usermanagement/  →  your-repo/backend/app/auth_usermanagement/
ferrouslabs-auth-system/frontend/src/auth_usermanagement/ →  your-repo/frontend/src/auth_usermanagement/
ferrouslabs-auth-system/backend/alembic/versions/         →  (merge into your alembic versions)
```

### Install Python Dependencies

Add to your host `requirements.txt`:

```
fastapi>=0.111.0
pydantic>=2.0.0
pydantic-settings>=2.0.0
sqlalchemy[asyncio]>=2.0.0
asyncpg>=0.29.0
alembic>=1.13.0
httpx>=0.27.0
boto3>=1.34.0
python-jose[cryptography]>=3.3.0
python-dotenv>=1.0.0
```

Your final project structure:

```
your-project/
├── backend/
│   ├── app/
│   │   ├── config.py                  ← host settings (you create)
│   │   ├── database.py                ← host DB runtime (you create)
│   │   ├── main.py                    ← host entrypoint (you create)
│   │   └── auth_usermanagement/       ← copied or symlinked module
│   ├── alembic/
│   │   ├── env.py                     ← host migration runner
│   │   └── versions/                  ← migration files
│   ├── alembic.ini
│   └── requirements.txt
├── frontend/
│   └── src/
│       └── auth_usermanagement/       ← copied or symlinked module
└── .env
```

---

## 4. Database Bridge — The One Rule

The auth module **never** creates its own engine, session factory, or declarative base. Your host owns all of these. The module imports them through a single bridge file at `app/auth_usermanagement/database.py`:

```python
# app/auth_usermanagement/database.py (already provided by the module)
from app.database import Base, AsyncSessionLocal, get_db, engine

__all__ = ["engine", "AsyncSessionLocal", "Base", "get_db"]
```

**Your host must provide** `app/database.py` that exports these four symbols:

```python
# app/database.py — your host owns this file
import os
from collections.abc import AsyncGenerator
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import declarative_base
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/myapp")
ASYNC_DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://", 1)

engine = create_async_engine(
    ASYNC_DATABASE_URL,
    pool_pre_ping=True,
    pool_recycle=3600,
)
AsyncSessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
Base = declarative_base()


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session
```

> **Rule:** `create_engine()`, `sessionmaker()`, and `declarative_base()` must NEVER appear inside `app/auth_usermanagement/`. Only the host defines these.

The auth module's models inherit from the host's `Base`, so they automatically register with the host's metadata and appear in Alembic auto-generation.

---

## 5. Host Settings

**File: `backend/app/config.py`**

Host owns root-level settings like CORS. Module settings remain in `auth_usermanagement/config.py`.

```python
from functools import lru_cache
import os
from pydantic_settings import BaseSettings, SettingsConfigDict


class HostSettings(BaseSettings):
    cors_allowed_origins: str = os.getenv(
        "CORS_ALLOWED_ORIGINS",
        "http://localhost:3000,http://localhost:5173",
    )

    @property
    def resolved_cors_allowed_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache()
def get_host_settings() -> HostSettings:
    return HostSettings()
```

---

## 6. Mount the API Router

**File: `backend/app/main.py`**

```python
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_host_settings
from app.database import AsyncSessionLocal
from app.auth_usermanagement.api import router as auth_router
from app.auth_usermanagement.config import get_settings
from app.auth_usermanagement.security.rate_limit_middleware import RateLimitMiddleware
from app.auth_usermanagement.security.security_headers_middleware import SecurityHeadersMiddleware
from app.auth_usermanagement.security.tenant_middleware import TenantContextMiddleware

app = FastAPI(title="My App")
settings = get_settings()
host_settings = get_host_settings()

# CORS — host owned
app.add_middleware(
    CORSMiddleware,
    allow_origins=host_settings.resolved_cors_allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Auth middleware stack (order matters — added last executes first)
app.add_middleware(TenantContextMiddleware, auth_prefix=settings.auth_api_prefix)
app.add_middleware(RateLimitMiddleware, auth_prefix=settings.auth_api_prefix, get_db=AsyncSessionLocal)
app.add_middleware(SecurityHeadersMiddleware)

# Mount auth routes
app.include_router(auth_router, prefix=settings.auth_api_prefix, tags=["auth"])

# Your own routes
@app.get("/health")
async def health():
    return {"status": "ok"}
```

### Middleware Execution Order

Requests flow through middleware in reverse registration order:

```
Request → SecurityHeaders → RateLimit → TenantContext → Route Handler
Response ← SecurityHeaders ← RateLimit ← TenantContext ← Route Handler
```

- **SecurityHeadersMiddleware**: Adds CSP, X-Frame-Options, etc. to every response
- **RateLimitMiddleware**: IP-based rate limiting on sensitive auth endpoints (pass `get_db=AsyncSessionLocal` for persistent PostgreSQL storage; omit for in-memory fallback)
- **TenantContextMiddleware**: Validates X-Tenant-ID or X-Scope-Type/X-Scope-ID headers, stores on `request.state`

---

## 7. Environment Variables

**File: `.env`**

```env
# Database (host owned)
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/myapp

# CORS (host owned)
CORS_ALLOWED_ORIGINS=http://localhost:3000,http://localhost:5173

# Cognito (module settings)
COGNITO_REGION=eu-west-1
COGNITO_USER_POOL_ID=eu-west-1_XXXXXXXXX
COGNITO_CLIENT_ID=your-cognito-app-client-id
COGNITO_DOMAIN=your-domain.auth.eu-west-1.amazoncognito.com

# SES (optional — for invitation emails)
SES_REGION=eu-west-1
SES_SENDER_EMAIL=noreply@yourdomain.com

# Frontend URL (for invitation links)
FRONTEND_URL=http://localhost:5173

# Cookie settings
COOKIE_SECURE=false       # set true in production

# Module prefix (default: /auth)
AUTH_API_PREFIX=/auth
AUTH_NAMESPACE=authum

# Auth mode: hosted_ui (default) or custom_ui (app-owned login/signup forms)
# AUTH_MODE=custom_ui
```

### Frontend `.env`

```env
VITE_API_BASE_URL=http://localhost:8000
VITE_COGNITO_DOMAIN=your-domain.auth.eu-west-1.amazoncognito.com
VITE_COGNITO_CLIENT_ID=your-cognito-app-client-id
VITE_COGNITO_REDIRECT_URI=http://localhost:5173/callback
# VITE_AUTH_MODE=custom_ui
```

---

## 8. Roles and Permissions

**File: `backend/app/auth_usermanagement/auth_config.yaml`**

This YAML drives the entire permission system. Edit it to match your application.

```yaml
version: "3.0"

layers:
  account:
    enabled: true
    display_name: "Account"       # Change to "Company", "Organization", etc.
  space:
    enabled: true
    display_name: "Space"         # Change to "Team", "Project", etc.

inheritance:
  account_member_space_access: none   # none | space_viewer | space_member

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

Add custom permissions using `noun:verb` format and use them in route guards:

```python
@router.post("/reports")
async def generate_report(
    ctx: ScopeContext = Depends(require_permission("reports:generate")),
    db: AsyncSession = Depends(get_db),
):
    ...
```

---

## 9. Run Migrations

### Option A — Copy migrations (if module was copied)

Copy migration files from `backend/alembic/versions/` into your project's `alembic/versions/`, then:

```bash
cd backend
alembic upgrade head
```

### Option B — Multi-location (if using submodule)

In `alembic.ini`:

```ini
[alembic]
script_location = %(here)s/alembic
version_locations = %(here)s/alembic/versions %(here)s/vendor/ferrouslabs-auth-system/backend/alembic/versions
```

### Configure `alembic/env.py`

```python
import sys
from pathlib import Path
from logging.config import fileConfig
from sqlalchemy import engine_from_config, pool
from alembic import context

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import Base, DATABASE_URL
from app.auth_usermanagement.models import (
    Tenant, User, Membership, Invitation, Session, RefreshTokenStore,
    AuditEvent, RoleDefinition, PermissionGrant, Space, RateLimitHit,
)

config = context.config
config.set_main_option("sqlalchemy.url", DATABASE_URL)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata
```

> **Note:** Alembic runs migrations synchronously using the plain `DATABASE_URL` (not the asyncpg URL). No async driver is needed for migrations.

### Migration chain

The module provides 18 migration files that create these tables in order:
1. `users`, `tenants`, `memberships`, `invitations` (core)
2. `sessions`, `audit_events`, `rate_limit_hits` (tracking)
3. `refresh_tokens` (cookie auth)
4. `role_definitions`, `permission_grants` (v3.0 RBAC)
5. `spaces` (sub-tenant grouping)
6. Row-level security policies (PostgreSQL only)

### Multiple heads (submodule + host migrations)

When independent migration chains exist, Alembic reports multiple heads. Merge them once:

```bash
alembic merge heads -m "merge host and auth module migrations"
```

---

## 10. Frontend Wiring

### Configure Frontend Environment

Set `VITE_AUTH_MODE=custom_ui` if using custom UI mode (matching the backend).

### Wrap Your App

```jsx
import { AuthProvider, ProtectedRoute, TenantSwitcher, useAuth } from './auth_usermanagement'

function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route path="/callback" element={<CallbackHandler />} />
        <Route path="/dashboard" element={
          <ProtectedRoute>
            <Dashboard />
          </ProtectedRoute>
        } />
      </Routes>
    </AuthProvider>
  )
}
```

### Available Frontend Exports

```javascript
// Context & hooks
AuthProvider, useAuth, useCurrentUser, useTenant, useRole, useSpace

// Components
LoginForm, ProtectedRoute, TenantSwitcher, RoleSelector,
InviteUserModal, UserList, SessionPanel, AcceptInvitation,
ToastProvider, AdminDashboard

// Custom UI components (AUTH_MODE=custom_ui)
CustomLoginForm, CustomSignupForm, InviteSetPassword, ForgotPasswordForm

// Services
authApi, cognitoClient, customAuthApi
```

### Vite Proxy

Configure your Vite dev server to proxy `/auth` to your backend:

```js
// vite.config.js
export default defineConfig({
  server: {
    proxy: {
      '/auth': {
        target: 'http://localhost:8000',
        changeOrigin: true
      }
    }
  }
})
```

---

## 11. Phase 1 Verification Checklist

### Backend

```bash
# Install deps
cd backend
pip install -r requirements.txt

# Run migrations
alembic upgrade head

# Start server
uvicorn app.main:app --host 0.0.0.0 --port 8000

# Health check
curl http://localhost:8000/health
# → {"status": "ok"}

# Should return 401 (no token)
curl http://localhost:8000/auth/me
# → {"detail": "Not authenticated"}

# Config endpoints (no auth required)
curl http://localhost:8000/auth/config/roles
curl http://localhost:8000/auth/config/permissions
```

### Frontend

```bash
cd frontend
npm install
npm run dev
# Open http://localhost:5173 → Click Sign In → Cognito login → User synced
```

### Tests

```bash
cd backend

# Standard unit tests (SQLite, fast)
pytest -q tests

# Real Cognito integration (requires valid Cognito config + AWS credentials)
RUN_COGNITO_TESTS=1 pytest -q tests/test_cognito_integration.py

# PostgreSQL RLS verification (requires Postgres DATABASE_URL)
RUN_POSTGRES_RLS_TESTS=1 DATABASE_URL=postgresql://... pytest -q tests/test_row_level_security.py
```

### Integration Boundary Tests

```bash
# Verify module doesn't violate host ownership rules
pytest -v tests/test_db_runtime_guardrails.py tests/test_db_ownership_boundary.py
```

---

## 12. Cleanup Job Setup

The module provides `cleanup_service.run_full_cleanup()` for purging expired data. Call it on a schedule.

### Option A: Cron + Management Script

```python
# backend/scripts/run_cleanup.py
import asyncio
from app.database import AsyncSessionLocal
from app.auth_usermanagement.services.cleanup_service import run_full_cleanup

async def main():
    async with AsyncSessionLocal() as db:
        result = await run_full_cleanup(
            db,
            invitation_days=30,
            rate_limit_hours=24,
            audit_retention_days=365,
        )
        print(f"Cleanup: {result}")

asyncio.run(main())
```

```bash
# Run nightly at 2 AM
0 2 * * * cd /app && python scripts/run_cleanup.py
```

### Default Retention Periods

| Data | Default Retention |
|---|---|
| Expired refresh tokens | Immediate (past `expires_at`) |
| Expired/revoked invitations | 30 days |
| Rate-limit hit records | 24 hours |
| Audit events | 365 days (configurable, 0 = skip) |

---

## 13. Docker Local Development

A `docker-compose.yml` is provided at the project root:

```bash
docker compose up --build
```

| Service | Port | Purpose |
|---|---|---|
| **db** | 5432 | PostgreSQL 15 with health check |
| **backend** | 8000 | FastAPI + auto-runs `alembic upgrade head` |
| **frontend** | 5173 | Vite React dev server |

The database uses a named Docker volume (`pgdata`) so data persists across restarts. The compose file reads `backend/.env` for Cognito/SES credentials.

---

## 14. Architectural Rules (Do Not Break)

| # | Rule |
|---|------|
| 1 | **No DB runtime creation.** Never add `create_engine()`, `sessionmaker()`, or `declarative_base()` inside `auth_usermanagement/`. |
| 2 | **Single import boundary.** Only `database.py` may use `from app.database import`. All other files use `from ..database import Base` or `from ..database import get_db`. |
| 3 | **Services never create sessions.** Every service function receives `db: AsyncSession` as its first argument. |
| 4 | **No host-level settings.** Never define `DATABASE_URL`, `CORS_ALLOWED_ORIGINS`, or any host setting inside the module. All module env vars use `AUTH_*` or `COGNITO_*` prefixes. |
| 5 | **Middleware must not create DB sessions.** Header pre-checks only; DB validation happens in dependency injection path. |
| 6 | **Migration execution by host only.** Module defines schema/migration assets; host's Alembic pipeline runs them. |
| 7 | **Invitation tokens are hashed.** `sha256(raw_token)` stored in DB. Raw token returned only from `create_invitation()`. |
| 8 | **Platform admin bypasses all permission checks.** `ScopeContext.is_super_admin=True` → `has_permission()` always `True`. |
| 9 | **Last owner protection.** Cannot remove or demote the last `account_owner`. |
| 10 | **Cognito sign-out on suspension.** `suspend_user()` calls `AdminUserGlobalSignOut`. |
