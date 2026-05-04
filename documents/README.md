# ferrouslabs-auth — Documentation

Last updated: 2026-03-28

---

## Reading Order

| # | Document | What it covers | Audience |
|---|----------|---------------|----------|
| 1 | [auth-developer-quickstart.md](auth-developer-quickstart.md) | Installation, database bridge, router mounting, env vars, migrations, frontend wiring, verification checklist | Developers |
| 2 | [auth-host-integration-guide.md](auth-host-integration-guide.md) | Domain mapping (YAML), FK patterns, extension tables, service hooks, scope architecture, working examples | Developers |
| 3 | [auth-cognito-playbook.md](auth-cognito-playbook.md) | Cognito base setup, Custom UI mode, SSO federation planning, provider configuration | Developers, Ops |
| 4 | [auth-ai-agent-reference.md](auth-ai-agent-reference.md) | File tree, data model, permissions, all API endpoints, async service signatures, key invariants | AI agents, Developers |
| 5 | [auth-shipping-readiness-report.md](auth-shipping-readiness-report.md) | Production hardening status, test suite summary, integration compliance, remaining backlog, deployment checklist | All |
| 6 | [auth-v1-current-state-report.md](auth-v1-current-state-report.md) | Historical snapshot of v1.0 architecture (pre-async) — security model, flows, test coverage | Reference |
| — | [improvement_plan.md](improvement_plan.md) | P0/P1/P2 production hardening backlog with effort estimates | Developers |
| — | [module_blueprint.md](module_blueprint.md) | Template for building new reusable modules following the same architecture | AI agents, Developers |

## Archived

| Folder | Contents |
|--------|----------|
| [old_docs/](old_docs/) | v1/v2 planning, implementation summaries, priority reports — historical reference |

---

## Quick Commands

```bash
# Backend tests (601 tests)
cd backend && pytest -q tests

# PostgreSQL RLS
RUN_POSTGRES_RLS_TESTS=1 pytest -q tests/test_row_level_security.py

# Real Cognito integration
RUN_COGNITO_TESTS=1 pytest -q tests/test_cognito_integration.py

# Frontend
cd frontend && npx vitest run

# Dev servers
cd backend && uvicorn app.main:app --port 8000 --reload
cd frontend && npm run dev
```
- `/documents` - All project documentation consolidated in one folder

**Database:** PostgreSQL (currently local, migration to RDS pending)

**Auth Provider:** AWS Cognito (eu-west-1)

**Email Service:** AWS SES (eu-west-1)
