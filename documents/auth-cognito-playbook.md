# Cognito Playbook — ferrouslabs-auth

> Complete Cognito reference: base setup, Custom UI mode, SSO federation planning, and security considerations.

---

## Table of Contents

1. [Cognito Base Setup (Completed)](#1-cognito-base-setup)
2. [Custom UI Mode](#2-custom-ui-mode)
3. [SSO Federation (Future)](#3-sso-federation)
4. [Provider Configuration](#4-provider-configuration)
5. [SSO Implementation Plan](#5-sso-implementation-plan)
6. [Security](#6-security)
7. [Testing](#7-testing)
8. [Migration & Effort Estimates](#8-migration--effort-estimates)

---

## 1. Cognito Base Setup

This section documents the working Cognito configuration for email/password auth via PKCE OAuth2 code grant.

### 1.1 Create a User Pool

1. AWS Console → Cognito → User pools → **Create user pool**
2. Sign-in options: **email-based**
3. Required attributes: `email` (required), `name` (optional)
4. Password policy: default strong policy
5. MFA: optional for dev, recommended for production

### 1.2 Create an App Client

1. Inside user pool → App clients → **Create app client**
2. Authentication flows:
   - Authorization code grant (PKCE)
   - Refresh token auth
   - `ALLOW_USER_PASSWORD_AUTH` — **required only if using `AUTH_MODE=custom_ui`**
3. Token durations:
   - Access token: 60 minutes
   - ID token: 60 minutes
   - Refresh token: 30 days
4. **Do NOT** generate a client secret (public PKCE client)

### 1.3 Configure Hosted UI Domain

```
https://<your-prefix>.auth.<region>.amazoncognito.com
```

### 1.4 Callback & Sign-out URLs

**Callback URLs:**
```
http://localhost:5173/callback
https://your-production-domain.com/callback
```

**Sign-out URLs:**
```
http://localhost:5173
https://your-production-domain.com
```

### 1.5 Environment Variables

```env
# Backend (.env)
COGNITO_REGION=eu-west-1
COGNITO_USER_POOL_ID=eu-west-1_XXXXXXXXX
COGNITO_CLIENT_ID=your-app-client-id
COGNITO_DOMAIN=your-prefix.auth.eu-west-1.amazoncognito.com

# Frontend (.env)
VITE_COGNITO_DOMAIN=your-prefix.auth.eu-west-1.amazoncognito.com
VITE_COGNITO_CLIENT_ID=your-app-client-id
VITE_COGNITO_REDIRECT_URI=http://localhost:5173/callback
```

### 1.6 Verify the Setup

**Manual OAuth flow test (PowerShell):**

```powershell
$domain = "https://$env:COGNITO_DOMAIN"
$clientId = $env:COGNITO_CLIENT_ID
$redirect = "http://localhost:5173/callback"
Start-Process "$domain/login?client_id=$clientId&response_type=code&scope=email+openid+profile&redirect_uri=$redirect"

# After login, browser redirects to: http://localhost:5173/callback?code=<AUTH_CODE>
$code = "<paste-auth-code-here>"
$tokenResponse = Invoke-RestMethod -Method Post -Uri "$domain/oauth2/token" `
  -ContentType "application/x-www-form-urlencoded" `
  -Body "grant_type=authorization_code&client_id=$clientId&code=$code&redirect_uri=$redirect"

curl.exe -i -H "Authorization: Bearer $($tokenResponse.id_token)" http://localhost:8000/auth/debug-token
```

Expected: HTTP 200 with `status: valid` (requires `AUTH_DEBUG=1`).

**Automated integration tests:**

```bash
RUN_COGNITO_TESTS=1 pytest -q tests/test_cognito_integration.py
```

### 1.7 Troubleshooting

| Problem | Cause | Fix |
|---------|-------|-----|
| `Invalid request` on login page | Grant type / URL mismatch | Use `response_type=code` |
| `invalid_grant` on token exchange | Auth code expired or reused | Get fresh code, exchange immediately |
| 401 from `/auth/debug-token` | Token claims don't match config | Verify `COGNITO_USER_POOL_ID` and `COGNITO_CLIENT_ID` |
| PowerShell `curl` header errors | PowerShell aliases `curl` | Use `curl.exe` |
| Token `aud` mismatch | Wrong client ID | Check `aud` matches `COGNITO_CLIENT_ID` |
| Token `iss` mismatch | Wrong pool ID | Issuer must be `https://cognito-idp.<region>.amazonaws.com/<pool-id>` |

---

## 2. Custom UI Mode

### Overview

| Mode | How it works | Frontend |
|------|-------------|----------|
| `hosted_ui` (default) | Cognito Hosted UI redirects (OAuth2 + PKCE) | Module's `LoginForm` handles everything |
| `custom_ui` | App-owned forms → backend proxy → Cognito API | Host builds own forms OR uses reference components |

**When to use `custom_ui`:** You need control over login/signup UI — e.g. showing only a "set password" form for invited users.

### Enable Custom UI

```env
AUTH_MODE=custom_ui
```

This enables 7 endpoints under `/auth/custom/*`. All existing `hosted_ui` endpoints continue to work.

**Also required:** Enable `ALLOW_USER_PASSWORD_AUTH` on your Cognito app client (App integration → Auth Flows Configuration).

### Endpoints

All return 404 if `AUTH_MODE` is not `custom_ui`.

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/auth/custom/login` | Email + password login |
| POST | `/auth/custom/signup` | Self-service registration |
| POST | `/auth/custom/confirm` | Email verification code |
| POST | `/auth/custom/set-password` | NEW_PASSWORD_REQUIRED challenge (invited users) |
| POST | `/auth/custom/resend-code` | Resend verification code |
| POST | `/auth/custom/forgot-password` | Request password reset code |
| POST | `/auth/custom/confirm-forgot-password` | Confirm reset with code + new password |

> All `/auth/custom/*` endpoints skip `TenantContextMiddleware` — they are pre-authentication.

### Login Flow

```json
// POST /auth/custom/login
{ "email": "user@example.com", "password": "their_password" }

// Success
{
  "authenticated": true,
  "access_token": "eyJ...",
  "id_token": "eyJ...",
  "refresh_token": "eyJ...",
  "expires_in": 3600
}

// Invited user (needs to set password)
{
  "authenticated": false,
  "challenge": "NEW_PASSWORD_REQUIRED",
  "session": "AYA..."
}
```

**Post-login:** Call `loginWithTokens()` from `AuthProvider`, which stores the refresh cookie and registers a backend session automatically.

### Signup Flow

```json
// POST /auth/custom/signup
{ "email": "new@example.com", "password": "min_8_chars" }

// Response
{ "user_sub": "abc-123", "confirmed": false, "needs_confirmation": true }
```

If `needs_confirmation: true`, call `POST /auth/custom/confirm` with `{ "email": "...", "code": "123456" }`.

### Invited User Flow (Set Password)

This is the key scenario for `custom_ui`. When an admin invites a user:

1. Backend creates Cognito user with `FORCE_CHANGE_PASSWORD` status
2. Cognito sends a temporary password email
3. User enters temp password → backend returns `NEW_PASSWORD_REQUIRED` challenge
4. User sets permanent password → backend completes challenge → returns real tokens

```json
// POST /auth/custom/set-password
{
  "email": "invited@example.com",
  "new_password": "permanent_password_min8",
  "session": "AYA..."
}

// Response
{
  "authenticated": true,
  "access_token": "eyJ...",
  "id_token": "eyJ...",
  "refresh_token": "eyJ..."
}
```

### Forgot Password Flow

```json
// Step 1: POST /auth/custom/forgot-password
{ "email": "user@example.com" }
// Always returns same response (no email enumeration)
{ "message": "If an account exists for that email, a reset code has been sent." }

// Step 2: POST /auth/custom/confirm-forgot-password
{ "email": "user@example.com", "code": "123456", "new_password": "new_password_min8" }
{ "message": "Password reset successfully. You can now sign in." }
```

### Logout in Custom UI Mode

No Cognito redirect. `AuthProvider.logout()` automatically:
1. Revokes backend sessions
2. Clears HttpOnly refresh cookie
3. Clears local state

### Reference Components (optional)

| Component | Purpose | Key Props |
|-----------|---------|-----------|
| `CustomLoginForm` | Email + password login | `onSuccess(tokens)`, `onNewPasswordRequired({email, session})` |
| `CustomSignupForm` | Signup + email confirm | `onConfirmed(email)`, `onSwitchToLogin` |
| `InviteSetPassword` | Temp → permanent password | `email` (read-only), `onSuccess(tokens)` |
| `ForgotPasswordForm` | Two-step forgot password | `onBackToLogin`, `initialEmail` |

Exported from `auth_usermanagement/index.js`.

### Switching Between Modes

```env
AUTH_MODE=hosted_ui       # or remove variable (hosted_ui is default)
VITE_AUTH_MODE=hosted_ui
```

Purely a config switch — no code changes needed.

---

## 3. SSO Federation

> **Status: Future feature** — planning reference only, no code implementation yet.

### What SSO Does

SSO lets users log in via their company's identity provider (Google Workspace, Azure AD, Okta) instead of creating a separate password. Cognito acts as the federation broker — you're teaching it to trust external providers.

### Auth Flow Comparison

**Current (email/password):**
```
User → Cognito → types email + password → JWT issued → app syncs user
```

**With SSO:**
```
User → "Sign in with Google" → Google authenticates → Google tells Cognito "legit" → JWT issued → app syncs user
```

The JWT is identical in both cases. `sync_user_from_cognito()` works the same way.

### Multi-Tenant SSO Model

SSO is per-tenant, not global. Each tenant can independently:
- Enable/disable SSO
- Choose their identity provider
- Claim and verify their email domain
- Enforce SSO or allow both methods

| Scenario | Config |
|----------|--------|
| Entire tenant uses SSO | `sso_enabled=true`, `sso_enforce=true` |
| Mixed auth (employees SSO, contractors password) | `sso_enabled=true`, `sso_enforce=false` |
| User in multiple tenants | Each tenant's auth method is independent |
| No SSO | Default — everything works as today |

---

## 4. Provider Configuration

### Provider Comparison

| Provider | Best For | Setup Time | Cost |
|----------|----------|------------|------|
| Google OAuth | Quick testing, consumer apps | 10 min | Free |
| Google Workspace | Enterprise (domain-verified) | 10 min | Workspace subscription |
| Azure AD | Microsoft 365 enterprises | 20-30 min | Azure subscription |
| Okta | Dedicated identity platform | 20-30 min | Free trial |
| Generic SAML 2.0 | Custom enterprise IdPs | 30-60 min | Varies |

### Google OAuth Setup

1. [Google Cloud Console](https://console.cloud.google.com/) → Create project
2. Enable **Google+ API**
3. Configure **OAuth consent screen** (External, app name, support email)
4. Create **OAuth 2.0 Client ID** (Web application)
5. Set redirect URI: `https://<cognito-domain>/oauth2/idpresponse`
6. Save Client ID and Client Secret

### Azure AD Setup

1. [Azure Portal](https://portal.azure.com/) → App registrations → New registration
2. Supported account types: **Multitenant**
3. Redirect URI: Web → `https://<cognito-domain>/oauth2/idpresponse`
4. Certificates & secrets → New client secret → copy immediately
5. Note: Application (client) ID, Directory (tenant) ID

### Wire Provider into Cognito

1. Cognito → User Pools → Sign-in experience → Federated sign-in → Add identity provider
2. For Google: paste Client ID + Secret, scopes: `profile email openid`
3. For Azure: OIDC type, issuer: `https://login.microsoftonline.com/{tenant-id}/v2.0`
4. Map attributes: `email` → `email`, `name` → `name`
5. App client: enable provider + OAuth flows + scopes
6. Test: Hosted UI should show SSO button

---

## 5. SSO Implementation Plan

### Database Changes

```sql
-- New table
CREATE TABLE tenant_domains (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    domain VARCHAR(255) NOT NULL,
    verified BOOLEAN DEFAULT false,
    verification_token VARCHAR(255),
    sso_provider VARCHAR(50),
    created_at TIMESTAMP DEFAULT NOW()
);
CREATE UNIQUE INDEX idx_tenant_domains_domain ON tenant_domains(domain);

-- Alter tenants
ALTER TABLE tenants ADD COLUMN sso_enabled BOOLEAN DEFAULT false;
ALTER TABLE tenants ADD COLUMN sso_enforce BOOLEAN DEFAULT false;
ALTER TABLE tenants ADD COLUMN sso_provider VARCHAR(50);

-- Alter users
ALTER TABLE users ADD COLUMN sso_provider VARCHAR(50);
ALTER TABLE users ADD COLUMN sso_sub VARCHAR(255);
```

### New Service: `sso_service.py`

```python
async def handle_sso_login(sso_claims: dict, db: AsyncSession) -> User:
    """Called after Cognito SSO callback. JIT provisioning + tenant assignment."""

async def verify_domain_ownership(tenant_id: UUID, domain: str, db: AsyncSession) -> bool:
    """Check DNS TXT record for verification token."""

async def get_tenant_by_domain(domain: str, db: AsyncSession) -> Tenant | None:
    """Find which tenant owns a verified domain."""
```

### New Endpoints

| Method | Path | Guard | Purpose |
|--------|------|-------|---------|
| POST | `/tenants/{id}/domains` | `members:manage` | Add domain for verification |
| GET | `/tenants/{id}/domains/{domain}/verify` | `members:manage` | Check DNS and mark verified |
| DELETE | `/tenants/{id}/domains/{domain}` | `members:manage` | Remove domain |
| PATCH | `/tenants/{id}/sso-settings` | `members:manage` | Enable/disable SSO, set provider |

### Frontend SSO Login Button

```javascript
const handleSSOLogin = (provider) => {
  const params = new URLSearchParams({
    identity_provider: provider,
    redirect_uri: VITE_COGNITO_REDIRECT_URI,
    response_type: 'code',
    client_id: VITE_COGNITO_CLIENT_ID,
    scope: 'email openid profile',
  });
  window.location.href = `https://${VITE_COGNITO_DOMAIN}/oauth2/authorize?${params}`;
};
```

---

## 6. Security

### Custom UI Security Notes

- All Cognito API calls go through the backend — tokens never touch Cognito directly from the browser
- Refresh tokens stored in HttpOnly cookies (same as hosted_ui mode)
- Temporary passwords are generated server-side (24 chars) and sent by Cognito via email — never in API responses
- Rate limiting applies to custom endpoints same as all other auth endpoints
- CSRF cookie set with `path=/`; HttpOnly refresh cookie scoped to `/auth/token`
- Forgot password returns same response for non-existent emails (no enumeration)

### SSO Email Domain Verification

| Provider | Domain claim |
|----------|-------------|
| Google Workspace | `hd` (hosted domain) — absent = personal Gmail |
| Azure AD | `tid` (Azure tenant ID) |
| Okta | `org` claim |

### Account Takeover Prevention

If attacker registers `bob@acme.com` with password before real Bob SSOs:
1. SSO user arrives → check `email_verified` from provider
2. Existing user with `email_verified=false` → overwrite with SSO claims
3. Existing user with `email_verified=true` → require manual account linking
4. Always match on `sso_sub` first, email second

### Deprovisioning

| Level | Behavior |
|-------|----------|
| Basic SSO | Provider login stops working, existing tokens valid until expiry |
| With SCIM (future) | Provider webhook → `suspend_user()` immediately |

---

## 7. Testing

### Running Cognito Integration Tests

```bash
RUN_COGNITO_TESTS=1 pytest -q tests/test_cognito_integration.py
```

Requires valid Cognito config in `.env` and AWS credentials.

### Local SSO Testing

SSO providers require HTTPS. Options:
- **ngrok** (recommended): `ngrok http 5173` → use HTTPS URL in Cognito + provider config
- **hosts + self-signed cert**: Add `127.0.0.1 dev.yourapp.local`, configure Vite for HTTPS

### SSO Test Accounts

| Provider | How |
|----------|-----|
| Google Workspace | 14-day free trial → create test domain users |
| Azure AD | Microsoft 365 Developer Program (free, 90 days) |
| Okta | Free developer account at developer.okta.com |

### SSO Test Matrix

- [ ] New SSO user → auto-provisioned → correct tenant → default role
- [ ] Existing user SSO login → recognized → correct access
- [ ] SSO user in Tenant A + password user in Tenant B → tenant switcher shows both
- [ ] Different tenants with different providers
- [ ] `sso_enforce=true` blocks password login for that tenant
- [ ] `sso_enforce=false` allows both methods
- [ ] Cannot SSO without verified domain
- [ ] SSO gracefully handles provider downtime

---

## 8. Migration & Effort Estimates

### Migrating Existing Users to SSO

Recommended gradual approach:
1. Admin enables SSO with `sso_enforce=false`
2. Both methods work simultaneously
3. Show banner: "Your company now supports SSO! Click to link your account"
4. Users opt in → backend links SSO identity to existing account by email
5. After transition → admin sets `sso_enforce=true`

### Effort Estimate

| Phase | Estimate |
|-------|----------|
| Provider setup + Cognito federation (config only) | 2-4 hours |
| Database migrations | 2-3 hours |
| `sso_service.py` (domain verify, JIT provisioning, role mapping) | 8-12 hours |
| Admin API endpoints (4 routes) | 4-6 hours |
| Frontend: SSO login button + callback | 4-6 hours |
| Frontend: SSO admin settings page | 4-6 hours |
| Testing + edge cases | 8-12 hours |
| **Total (MVP, single provider)** | **32-48 hours** |
| **Each additional provider** | **8-14 hours** |

---

## References

- [AWS Cognito + Google Federation](https://docs.aws.amazon.com/cognito/latest/developerguide/cognito-user-identity-pools-google-identity-provider.html)
- [AWS Cognito + SAML Federation](https://docs.aws.amazon.com/cognito/latest/developerguide/cognito-user-identity-pools-saml-idp.html)
- [Google OAuth 2.0 for Web Apps](https://developers.google.com/identity/protocols/oauth2)
- [Microsoft Identity Platform](https://learn.microsoft.com/en-us/entra/identity-platform/)
- [Okta Developer Docs](https://developer.okta.com/docs/)
