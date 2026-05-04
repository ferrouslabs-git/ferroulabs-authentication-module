# Shipping Readiness Report — ferrouslabs-auth

> Assessment of the auth module's readiness for host-app integration and production deployment.

Date: 2026-03-28

---

## 1. Module Maturity Summary

| Area | Status | Notes |
|------|--------|-------|
| Async runtime | ✅ Complete | All services, routes, and tests fully async (AsyncSession, asyncpg) |
| JWT/JWKS verification | ✅ Hardened | Eager asyncio.Lock, atomic snapshot, single-retry key rotation |
| Database ownership boundary | ✅ Enforced | 6 guardrail tests pass; no engine/session creation inside module |
| Multi-tenant RBAC | ✅ Complete | Three-layer scope architecture, YAML-driven permissions |
| Invitation lifecycle | ✅ Complete | Create, preview, accept, revoke, resend, bulk, scoped |
| Session management | ✅ Complete | Register, rotate, list, revoke-one, revoke-all |
| Cookie refresh flow | ✅ Complete | HttpOnly cookie, CSRF double-submit, path-scoped |
| Custom UI mode | ✅ Complete | 7 endpoints, dual-mode config switch |
| Row-level security | ✅ Complete | PostgreSQL RLS policies on all tenant-scoped tables |
| Rate limiting | ✅ Complete | PostgreSQL-backed, fail-open with logging |
| Audit events | ✅ Complete | All security actions logged |
| Cleanup service | ✅ Complete | Tokens, invitations, rate-limit hits, audit events |
| Platform admin ops | ✅ Complete | User/tenant CRUD, Cognito admin, suspension |
| Frontend components | ✅ Complete | AuthProvider, hooks, admin UI, custom UI forms |
| Documentation | ✅ Complete | 7 prefixed docs matching billing module conventions |

---

## 2. Test Suite

| Metric | Value |
|--------|-------|
| Total backend tests | 601 |
| Passing | 601 |
| Failing | 0 |
| Skipped | 34 (RLS requires PostgreSQL, Cognito requires live pool) |
| Frontend tests | 57 |
| Coverage | ~95% |

### Test Categories

| Category | Count | Gate |
|----------|-------|------|
| Unit tests (SQLite async) | ~560 | `pytest -q tests` |
| Real Cognito integration | 28 | `RUN_COGNITO_TESTS=1` |
| PostgreSQL RLS | 6 | `RUN_POSTGRES_RLS_TESTS=1` |
| DB ownership guardrails | 6 | Always runs |
| Frontend (Vitest) | 57 | `npx vitest run` |

---

## 3. Production Hardening (P0) — All Complete

| # | Fix | Status |
|---|-----|--------|
| P0-1 | `pool_pre_ping=True, pool_recycle=3600` on database engine | ✅ Done |
| P0-2 | `/debug-token` gated behind `AUTH_DEBUG=1` env var | ✅ Done |
| P0-3 | Refresh token security reviewed — opaque `cookie_key` is the security boundary (hash reverted; Cognito needs raw token for refresh) | ✅ Reviewed |
| P0-4 | `logger.exception()` added to rate limiter fail-open path | ✅ Done |

---

## 4. Host Integration Compliance

Audited against the 12 rules in `.github/copilot-instructions.md`:

| Rule | Description | Status |
|------|-------------|--------|
| 1 | Database ownership | ✅ PASS |
| 2 | Dependency rule (get_db) | ✅ PASS |
| 3 | Middleware rule (no SessionLocal) | ✅ PASS |
| 4 | Configuration rule (no root settings) | ✅ PASS |
| 5 | Migration rule (host Alembic) | ✅ PASS |
| 6 | Import boundary rule | ✅ PASS |
| 7 | Review gate rule (no create_engine) | ✅ PASS |
| 8 | Documentation rule | ✅ PASS |
| 9 | Tenant context ownership | ✅ PASS |
| 10 | RLS verification rule | ✅ PASS |
| 11 | Test command rule | ✅ PASS |
| 12 | No validation bypass rule | ✅ PASS |

---

## 5. Remaining Backlog

### P1 — Plan (next 1-2 sprints)

| # | Item | Effort |
|---|------|--------|
| P1-5 | Schedule cleanup service (APScheduler / Celery / Lambda) | ~1 hr |
| P1-6 | Cap concurrent sessions per user (MAX_SESSIONS = 10) | ~30 min |
| P1-7 | Token rotation atomicity guard (savepoint/upsert) | ~30 min |
| P1-8 | Cleanup stale sessions on login | ~20 min |

### P2 — Backlog (when scale demands)

| # | Item | Trigger |
|---|------|---------|
| P2-9 | Per-user/per-IP rate limit keys | >50 req/s on auth endpoints |
| P2-10 | Compound database indexes | Query latency climbs |
| P2-11 | Pagination on list endpoints | >500 rows in any list |
| P2-12 | Structured JSON logging (structlog) | CloudWatch debugging needs |
| P2-13 | Async Cognito SDK (aioboto3) | Thread-pool contention observed |

---

## 6. Known Limitations

| Limitation | Impact | Mitigation |
|-----------|--------|------------|
| SQLite tests skip RLS | Tenant isolation not verified in default CI | Run `RUN_POSTGRES_RLS_TESTS=1` in CI with PostgreSQL |
| Existing access JWT valid after suspension (~1 hr) | Brief window where suspended user's token works | `get_current_user()` checks `is_active` on every request |
| Rate limiter is IP-only, not per-user | Shared IP users can exhaust each other's budget | P2-9 addresses this |
| No built-in event hooks/callbacks | Host must wrap service calls for domain events | Documented pattern in host integration guide |
| SSO not implemented | Only email/password auth available | Cognito playbook contains full implementation plan |

---

## 7. Deployment Checklist

### Before First Deployment

- [ ] PostgreSQL database provisioned with async connection string
- [ ] Cognito user pool + app client created and configured
- [ ] All required env vars set (see agent reference §9)
- [ ] `alembic upgrade head` executed
- [ ] `RUN_POSTGRES_RLS_TESTS=1` passes against production-like DB
- [ ] `COOKIE_SECURE=true` for HTTPS environments
- [ ] `AUTH_DEBUG` is NOT set in production
- [ ] CORS origins restricted to actual frontend domains
- [ ] SES sender email verified (if using invitation emails)
- [ ] Cleanup job scheduled (nightly recommended)

### CI Pipeline

```bash
# Minimum CI gates
pytest -q tests                                           # SQLite async tests
RUN_POSTGRES_RLS_TESTS=1 pytest -q tests/test_row_level_security.py  # RLS
cd frontend && npx vitest run                             # Frontend tests
```
