# Future Change Log

This file tracks product and engineering changes that should be implemented later.

## 2026-04-08

### Invitation flow should stop pre-creating Cognito users

Status: Future change

Current behavior:
- In `custom_ui` mode, the backend pre-creates invited users in Cognito during invitation creation.
- That pushes invitees into the temporary-password and `NEW_PASSWORD_REQUIRED` path.

Desired future behavior:
- Creating an invitation should remain a local database operation plus invitation email.
- Cognito should not be called when the invite is sent.
- When the invitee opens the invitation link, the app should show an invite-aware signup flow.
- The invitee should not need to type their email again; the invited email should be fixed from the invitation record.
- The invitee should only provide password fields.
- After signup and authentication, the existing invitation acceptance flow should attach the membership.

Why this should change:
- Keeps invitation creation simpler and decoupled from Cognito.
- Avoids forcing invited users through the temporary-password flow.
- Better matches the intended model of "pending local invite first, account creation later".

Backend note:
- The current Cognito pre-creation hook lives in `backend/app/auth_usermanagement/api/route_helpers.py`.
- The local invitation flow already exists in `backend/app/auth_usermanagement/services/invitation_service.py`.

Open considerations for the future implementation:
- Decide how to handle invited emails that already have an existing Cognito account.
- Decide whether Cognito email confirmation should still run for invite-based signup.
- Make the frontend signup screen invite-aware so email is prefilled and locked.

### Space creation should not always auto-add the creator as a space member

Status: Future change

Current behavior:
- The backend space creation flow always adds the creator as a direct space member.
- `POST /spaces` calls `create_space(..., current_user.id)` in `backend/app/auth_usermanagement/api/space_routes.py`.
- `backend/app/auth_usermanagement/services/space_service.py` creates the `Space` and then inserts a `Membership` for the creator with `role_name="space_admin"`.
- This behavior is covered by the current tests in `backend/tests/test_space_service.py`.

Desired future behavior:
- Space creation should support product-specific behavior instead of always forcing creator membership.
- Some applications may want the creator to become a `space_admin`, but others need a provisioning flow where an account-level operator creates a space for a client without becoming a member of that space.
- The create-space path should support an explicit policy or option for whether the creator receives direct space membership.

Why this should change:
- The current behavior assumes that the actor who provisions a space is always part of that space.
- That assumption does not hold for delegated account owners, operators, or service users creating second-level tenants for clients.
- It mixes two separate concerns: provisioning a space and assigning space membership.

Backend note:
- There is already a separate inherited-access model in `backend/app/auth_usermanagement/security/dependencies.py` where some account-level roles resolve into space-level roles.
- If creator auto-membership becomes optional, review inherited account-to-space access as a separate policy decision.
- `list_user_spaces()` in `backend/app/auth_usermanagement/services/space_service.py` currently returns only spaces with direct active memberships, so its behavior may also need to change if provisioning without membership is supported.

Open considerations for the future implementation:
- Decide whether creator membership should be controlled by request input, role policy, or server-side configuration.
- Decide whether `account_owner` should continue to inherit `space_admin` access for all child spaces.
- Decide how "my spaces" should behave for users who can provision spaces but are not direct members.