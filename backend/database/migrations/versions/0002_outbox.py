"""Durable publication intent for gateway observations."""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE event_outbox (
            id uuid PRIMARY KEY,
            organization_id uuid NOT NULL REFERENCES organizations(id),
            event_id uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            published_at timestamptz,
            UNIQUE (organization_id, event_id),
            FOREIGN KEY (organization_id, event_id) REFERENCES security_events(organization_id, id)
        )
    """)
    op.execute("CREATE INDEX ix_outbox_pending ON event_outbox (organization_id, created_at) WHERE published_at IS NULL")
    op.execute("ALTER TABLE event_outbox ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE event_outbox FORCE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY tenant_scope ON event_outbox
                  USING (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid)""")
    op.execute("""CREATE FUNCTION enqueue_observation() RETURNS trigger LANGUAGE plpgsql AS $$
                  BEGIN
                      INSERT INTO event_outbox (id, organization_id, event_id)
                      VALUES (NEW.id, NEW.organization_id, NEW.id);
                      RETURN NEW;
                  END; $$""")
    op.execute("""CREATE TRIGGER queue_observation AFTER INSERT ON security_events
                  FOR EACH ROW EXECUTE FUNCTION enqueue_observation()""")


def downgrade():
    op.execute("DROP TRIGGER queue_observation ON security_events")
    op.execute("DROP FUNCTION enqueue_observation()")
    op.drop_table("event_outbox")
