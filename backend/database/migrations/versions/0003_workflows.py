"""Tenant-scoped runtime workflow history."""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE workflow_steps (
            id uuid PRIMARY KEY, organization_id uuid NOT NULL REFERENCES organizations(id),
            workflow_id uuid NOT NULL, request_id uuid NOT NULL, agent_ref uuid NOT NULL,
            evidence_ref uuid NOT NULL, sequence integer NOT NULL, state varchar(96) NOT NULL,
            role varchar(96), attempt integer NOT NULL, signal varchar(96),
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (organization_id, workflow_id, sequence),
            CHECK (sequence > 0 AND attempt >= 0)
        )
    """)
    op.execute("ALTER TABLE workflow_steps ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE workflow_steps FORCE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY tenant_scope ON workflow_steps
                  USING (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid)""")


def downgrade():
    op.drop_table("workflow_steps")
