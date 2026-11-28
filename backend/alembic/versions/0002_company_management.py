"""Company management, user full_name, tenant available_roles, and tenant_invites with RLS.

Revision ID: 0002_company_management
Revises: 0001_initial_schema
Create Date: 2026-11-28 04:15:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_company_management"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("full_name", sa.String(length=255), nullable=True))

    op.add_column(
        "tenants",
        sa.Column(
            "available_roles",
            postgresql.ARRAY(sa.String()),
            server_default=sa.text("ARRAY['public','hr','finance','engineering']::varchar[]"),
            nullable=False,
        ),
    )

    op.create_table(
        "tenant_invites",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column(
            "roles",
            postgresql.ARRAY(sa.String()),
            server_default=sa.text("ARRAY['public']::varchar[]"),
            nullable=False,
        ),
        sa.Column(
            "is_tenant_admin",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("invited_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "status",
            sa.String(length=16),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["invited_by_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_tenant_invites_token_hash",
        "tenant_invites",
        ["token_hash"],
        unique=True,
    )
    op.create_index(
        "ix_tenant_invites_tenant_status",
        "tenant_invites",
        ["tenant_id", "status"],
    )

    op.execute("ALTER TABLE tenant_invites ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE tenant_invites FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY invite_isolation ON tenant_invites
            USING (
                tenant_id::text = current_setting('app.current_tenant_id', true)
                OR token_hash = current_setting('app.current_invite_token_hash', true)
            )
        """
    )

    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'vaultrag_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON tenant_invites TO vaultrag_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS invite_isolation ON tenant_invites")
    op.drop_index("ix_tenant_invites_tenant_status", table_name="tenant_invites")
    op.drop_index("ix_tenant_invites_token_hash", table_name="tenant_invites")
    op.drop_table("tenant_invites")
    op.drop_column("tenants", "available_roles")
    op.drop_column("users", "full_name")
