"""add_platform_roles_and_sentinel_tenant

Revision ID: a2b3c4d5e6f7
Revises: f6a7b8c9d0e1
Create Date: 2026-05-04 00:00:00.000000

Upserts platform_admin, platform_service, platform_viewer role definitions and
their permission grants into the existing tables, and seeds the platform sentinel
tenant row (nil UUID) required as FK for platform-scoped invitations.
"""
from typing import Sequence, Union
from datetime import datetime

from alembic import op
import sqlalchemy as sa


revision: str = 'a2b3c4d5e6f7'
down_revision: Union[str, Sequence[str], None] = 'f6a7b8c9d0e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

PLATFORM_SENTINEL_ID = "00000000-0000-0000-0000-000000000000"

_NEW_ROLES = [
    {
        "name": "platform_admin",
        "display_name": "Platform Admin",
        "permissions": ["platform:configure", "accounts:manage", "users:suspend"],
    },
    {
        "name": "platform_service",
        "display_name": "Platform Service",
        "permissions": ["accounts:manage"],
    },
    {
        "name": "platform_viewer",
        "display_name": "Platform Viewer",
        "permissions": ["account:read"],
    },
]

_STRUCTURAL_PERMISSIONS = frozenset({
    "platform:configure", "accounts:manage", "account:delete", "account:read",
    "spaces:create", "space:delete", "space:configure", "space:read",
    "members:manage", "members:invite", "users:suspend",
})


def upgrade() -> None:
    now = datetime.utcnow()
    conn = op.get_bind()

    # ── Upsert role_definitions ────────────────────────────────────────────────
    for role in _NEW_ROLES:
        existing = conn.execute(
            sa.text("SELECT 1 FROM role_definitions WHERE name = :n"),
            {"n": role["name"]},
        ).fetchone()

        if existing:
            conn.execute(
                sa.text(
                    "UPDATE role_definitions SET display_name = :dn WHERE name = :n"
                ),
                {"dn": role["display_name"], "n": role["name"]},
            )
        else:
            conn.execute(
                sa.text(
                    "INSERT INTO role_definitions (name, layer, display_name, is_builtin, created_at) "
                    "VALUES (:name, 'platform', :dn, TRUE, :now)"
                ),
                {"name": role["name"], "dn": role["display_name"], "now": now},
            )

        # ── Upsert permission_grants ───────────────────────────────────────────
        for perm in role["permissions"]:
            perm_type = "structural" if perm in _STRUCTURAL_PERMISSIONS else "product"
            existing_perm = conn.execute(
                sa.text(
                    "SELECT 1 FROM permission_grants WHERE role_name = :r AND permission = :p"
                ),
                {"r": role["name"], "p": perm},
            ).fetchone()

            if not existing_perm:
                conn.execute(
                    sa.text(
                        "INSERT INTO permission_grants (role_name, permission, permission_type) "
                        "VALUES (:r, :p, :pt)"
                    ),
                    {"r": role["name"], "p": perm, "pt": perm_type},
                )

    # ── Seed platform sentinel tenant ─────────────────────────────────────────
    existing_sentinel = conn.execute(
        sa.text("SELECT 1 FROM tenants WHERE id = :id"),
        {"id": PLATFORM_SENTINEL_ID},
    ).fetchone()

    if not existing_sentinel:
        conn.execute(
            sa.text(
                "INSERT INTO tenants (id, name, plan, status, created_at, updated_at) "
                "VALUES (:id, 'Platform', 'platform', 'active', :now, :now)"
            ),
            {"id": PLATFORM_SENTINEL_ID, "now": now},
        )


def downgrade() -> None:
    conn = op.get_bind()

    for role in _NEW_ROLES:
        conn.execute(
            sa.text("DELETE FROM permission_grants WHERE role_name = :r"),
            {"r": role["name"]},
        )
        conn.execute(
            sa.text("DELETE FROM role_definitions WHERE name = :n"),
            {"n": role["name"]},
        )

    conn.execute(
        sa.text("DELETE FROM tenants WHERE id = :id"),
        {"id": PLATFORM_SENTINEL_ID},
    )
