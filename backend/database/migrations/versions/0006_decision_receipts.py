"""Atomically record a tenant decision receipt and pending gateway notifications."""
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE decision_receipts (
        id uuid PRIMARY KEY, organization_id uuid NOT NULL REFERENCES organizations(id),
        created_at timestamptz NOT NULL DEFAULT now(), summary jsonb NOT NULL)""")
    op.execute("ALTER TABLE decision_receipts ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE decision_receipts FORCE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY tenant_scope ON decision_receipts USING
               (organization_id = NULLIF(current_setting('sentinel.organization_id',true),'')::uuid)""")


def downgrade():
    op.drop_table("decision_receipts")
