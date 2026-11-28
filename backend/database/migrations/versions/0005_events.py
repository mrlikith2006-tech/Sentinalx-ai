from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE event_deliveries (
        organization_id uuid REFERENCES organizations(id), event_id uuid,
        envelope jsonb NOT NULL, state varchar(96) NOT NULL CHECK (state IN ('pending','failed','delivered')),
        created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (organization_id,event_id))""")
    op.execute("""CREATE INDEX ix_event_delivery_recovery ON event_deliveries
               (organization_id,created_at,event_id) WHERE state <> 'delivered'""")
    op.execute("ALTER TABLE event_deliveries ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE event_deliveries FORCE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY tenant_scope ON event_deliveries USING
               (organization_id = NULLIF(current_setting('sentinel.organization_id',true),'')::uuid)""")


def downgrade():
    op.drop_table("event_deliveries")
