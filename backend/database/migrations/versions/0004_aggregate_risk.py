"""Reproducible aggregate assessments, separate from individual model predictions."""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE aggregate_risk_records (
        id uuid PRIMARY KEY, organization_id uuid NOT NULL REFERENCES organizations(id),
        created_at timestamptz NOT NULL DEFAULT now(), report jsonb NOT NULL)""")
    op.execute("CREATE INDEX ix_aggregate_risk_timeline ON aggregate_risk_records (organization_id, created_at, id)")
    op.execute("ALTER TABLE aggregate_risk_records ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE aggregate_risk_records FORCE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY tenant_scope ON aggregate_risk_records
               USING (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid)""")


def downgrade():
    op.drop_table("aggregate_risk_records")
