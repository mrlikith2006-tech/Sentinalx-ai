"""Initial organization-scoped metadata schema."""
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE organizations (
	organization_ref UUID NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (organization_ref)
)""")
    op.execute("""ALTER TABLE organizations ENABLE ROW LEVEL SECURITY""")
    op.execute("""ALTER TABLE organizations FORCE ROW LEVEL SECURITY""")
    op.execute("""CREATE POLICY tenant_scope ON organizations USING (id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid) WITH CHECK (id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid)""")
    op.execute("""CREATE TABLE agent_refs (
	agent_ref UUID NOT NULL, 
	organization_id UUID NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (organization_id, id), 
	UNIQUE (organization_id, agent_ref), 
	FOREIGN KEY(organization_id) REFERENCES organizations (id)
)""")
    op.execute("""CREATE INDEX ix_agent_refs_timeline ON agent_refs (organization_id, created_at, id)""")
    op.execute("""ALTER TABLE agent_refs ENABLE ROW LEVEL SECURITY""")
    op.execute("""ALTER TABLE agent_refs FORCE ROW LEVEL SECURITY""")
    op.execute("""CREATE POLICY tenant_scope ON agent_refs USING (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid) WITH CHECK (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid)""")
    op.execute("""CREATE TABLE model_metadata (
	model_ref UUID NOT NULL, 
	version VARCHAR(96) NOT NULL, 
	organization_id UUID NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (organization_id, id), 
	UNIQUE (organization_id, model_ref, version), 
	FOREIGN KEY(organization_id) REFERENCES organizations (id)
)""")
    op.execute("""CREATE INDEX ix_model_metadata_timeline ON model_metadata (organization_id, created_at, id)""")
    op.execute("""ALTER TABLE model_metadata ENABLE ROW LEVEL SECURITY""")
    op.execute("""ALTER TABLE model_metadata FORCE ROW LEVEL SECURITY""")
    op.execute("""CREATE POLICY tenant_scope ON model_metadata USING (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid) WITH CHECK (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid)""")
    op.execute("""CREATE TABLE policy_refs (
	policy_ref UUID NOT NULL, 
	version VARCHAR(96) NOT NULL, 
	organization_id UUID NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (organization_id, id), 
	UNIQUE (organization_id, policy_ref, version), 
	FOREIGN KEY(organization_id) REFERENCES organizations (id)
)""")
    op.execute("""CREATE INDEX ix_policy_refs_timeline ON policy_refs (organization_id, created_at, id)""")
    op.execute("""ALTER TABLE policy_refs ENABLE ROW LEVEL SECURITY""")
    op.execute("""ALTER TABLE policy_refs FORCE ROW LEVEL SECURITY""")
    op.execute("""CREATE POLICY tenant_scope ON policy_refs USING (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid) WITH CHECK (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid)""")
    op.execute("""CREATE TABLE research_experiments (
	experiment_ref UUID NOT NULL, 
	dataset_ref UUID NOT NULL, 
	organization_id UUID NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (organization_id, id), 
	UNIQUE (organization_id, experiment_ref), 
	FOREIGN KEY(organization_id) REFERENCES organizations (id)
)""")
    op.execute("""CREATE INDEX ix_research_experiments_timeline ON research_experiments (organization_id, created_at, id)""")
    op.execute("""ALTER TABLE research_experiments ENABLE ROW LEVEL SECURITY""")
    op.execute("""ALTER TABLE research_experiments FORCE ROW LEVEL SECURITY""")
    op.execute("""CREATE POLICY tenant_scope ON research_experiments USING (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid) WITH CHECK (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid)""")
    op.execute("""CREATE TABLE service_health (
	service VARCHAR(96) NOT NULL, 
	status VARCHAR(96) NOT NULL, 
	organization_id UUID NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (organization_id, id), 
	CHECK (status IN ('healthy','degraded','unavailable')), 
	FOREIGN KEY(organization_id) REFERENCES organizations (id)
)""")
    op.execute("""CREATE INDEX ix_service_health_timeline ON service_health (organization_id, created_at, id)""")
    op.execute("""ALTER TABLE service_health ENABLE ROW LEVEL SECURITY""")
    op.execute("""ALTER TABLE service_health FORCE ROW LEVEL SECURITY""")
    op.execute("""CREATE POLICY tenant_scope ON service_health USING (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid) WITH CHECK (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid)""")
    op.execute("""CREATE TABLE users (
	subject_ref UUID NOT NULL, 
	organization_id UUID NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (organization_id, id), 
	UNIQUE (organization_id, subject_ref), 
	FOREIGN KEY(organization_id) REFERENCES organizations (id)
)""")
    op.execute("""CREATE INDEX ix_users_timeline ON users (organization_id, created_at, id)""")
    op.execute("""ALTER TABLE users ENABLE ROW LEVEL SECURITY""")
    op.execute("""ALTER TABLE users FORCE ROW LEVEL SECURITY""")
    op.execute("""CREATE POLICY tenant_scope ON users USING (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid) WITH CHECK (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid)""")
    op.execute("""CREATE TABLE agent_sessions (
	agent_id UUID NOT NULL, 
	user_id UUID NOT NULL, 
	session_ref UUID NOT NULL, 
	organization_id UUID NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (organization_id, id), 
	FOREIGN KEY(organization_id, agent_id) REFERENCES agent_refs (organization_id, id), 
	FOREIGN KEY(organization_id, user_id) REFERENCES users (organization_id, id), 
	UNIQUE (organization_id, session_ref), 
	FOREIGN KEY(organization_id) REFERENCES organizations (id)
)""")
    op.execute("""CREATE INDEX ix_agent_sessions_agent_id ON agent_sessions (organization_id, agent_id)""")
    op.execute("""CREATE INDEX ix_agent_sessions_timeline ON agent_sessions (organization_id, created_at, id)""")
    op.execute("""CREATE INDEX ix_agent_sessions_user_id ON agent_sessions (organization_id, user_id)""")
    op.execute("""ALTER TABLE agent_sessions ENABLE ROW LEVEL SECURITY""")
    op.execute("""ALTER TABLE agent_sessions FORCE ROW LEVEL SECURITY""")
    op.execute("""CREATE POLICY tenant_scope ON agent_sessions USING (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid) WITH CHECK (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid)""")
    op.execute("""CREATE TABLE benchmark_results (
	experiment_id UUID NOT NULL, 
	metric VARCHAR(96) NOT NULL, 
	unit VARCHAR(96) NOT NULL, 
	value FLOAT NOT NULL, 
	organization_id UUID NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (organization_id, id), 
	FOREIGN KEY(organization_id, experiment_id) REFERENCES research_experiments (organization_id, id), 
	CHECK (value > '-Infinity'::float8 AND value < 'Infinity'::float8), 
	FOREIGN KEY(organization_id) REFERENCES organizations (id)
)""")
    op.execute("""CREATE INDEX ix_benchmark_results_experiment_id ON benchmark_results (organization_id, experiment_id)""")
    op.execute("""CREATE INDEX ix_benchmark_results_timeline ON benchmark_results (organization_id, created_at, id)""")
    op.execute("""ALTER TABLE benchmark_results ENABLE ROW LEVEL SECURITY""")
    op.execute("""ALTER TABLE benchmark_results FORCE ROW LEVEL SECURITY""")
    op.execute("""CREATE POLICY tenant_scope ON benchmark_results USING (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid) WITH CHECK (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid)""")
    op.execute("""CREATE TABLE security_events (
	session_id UUID NOT NULL, 
	policy_id UUID NOT NULL, 
	request_id UUID NOT NULL, 
	kind VARCHAR(96) NOT NULL, 
	organization_id UUID NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (organization_id, id), 
	FOREIGN KEY(organization_id, session_id) REFERENCES agent_sessions (organization_id, id), 
	FOREIGN KEY(organization_id, policy_id) REFERENCES policy_refs (organization_id, id), 
	UNIQUE (organization_id, request_id, kind), 
	FOREIGN KEY(organization_id) REFERENCES organizations (id)
)""")
    op.execute("""CREATE INDEX ix_security_events_policy_id ON security_events (organization_id, policy_id)""")
    op.execute("""CREATE INDEX ix_security_events_session_id ON security_events (organization_id, session_id)""")
    op.execute("""CREATE INDEX ix_security_events_timeline ON security_events (organization_id, created_at, id)""")
    op.execute("""ALTER TABLE security_events ENABLE ROW LEVEL SECURITY""")
    op.execute("""ALTER TABLE security_events FORCE ROW LEVEL SECURITY""")
    op.execute("""CREATE POLICY tenant_scope ON security_events USING (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid) WITH CHECK (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid)""")
    op.execute("""CREATE TABLE approval_refs (
	event_id UUID NOT NULL, 
	approval_ref UUID NOT NULL, 
	organization_id UUID NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (organization_id, id), 
	FOREIGN KEY(organization_id, event_id) REFERENCES security_events (organization_id, id), 
	UNIQUE (organization_id, approval_ref), 
	FOREIGN KEY(organization_id) REFERENCES organizations (id)
)""")
    op.execute("""CREATE INDEX ix_approval_refs_event_id ON approval_refs (organization_id, event_id)""")
    op.execute("""CREATE INDEX ix_approval_refs_timeline ON approval_refs (organization_id, created_at, id)""")
    op.execute("""ALTER TABLE approval_refs ENABLE ROW LEVEL SECURITY""")
    op.execute("""ALTER TABLE approval_refs FORCE ROW LEVEL SECURITY""")
    op.execute("""CREATE POLICY tenant_scope ON approval_refs USING (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid) WITH CHECK (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid)""")
    op.execute("""CREATE TABLE audit_refs (
	event_id UUID NOT NULL, 
	audit_ref UUID NOT NULL, 
	organization_id UUID NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (organization_id, id), 
	FOREIGN KEY(organization_id, event_id) REFERENCES security_events (organization_id, id), 
	UNIQUE (organization_id, audit_ref), 
	FOREIGN KEY(organization_id) REFERENCES organizations (id)
)""")
    op.execute("""CREATE INDEX ix_audit_refs_event_id ON audit_refs (organization_id, event_id)""")
    op.execute("""CREATE INDEX ix_audit_refs_timeline ON audit_refs (organization_id, created_at, id)""")
    op.execute("""ALTER TABLE audit_refs ENABLE ROW LEVEL SECURITY""")
    op.execute("""ALTER TABLE audit_refs FORCE ROW LEVEL SECURITY""")
    op.execute("""CREATE POLICY tenant_scope ON audit_refs USING (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid) WITH CHECK (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid)""")
    op.execute("""CREATE TABLE risk_assessments (
	event_id UUID NOT NULL, 
	model_id UUID NOT NULL, 
	score FLOAT NOT NULL, 
	organization_id UUID NOT NULL, 
	id UUID NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (organization_id, id), 
	FOREIGN KEY(organization_id, event_id) REFERENCES security_events (organization_id, id), 
	FOREIGN KEY(organization_id, model_id) REFERENCES model_metadata (organization_id, id), 
	CHECK (score >= 0 AND score <= 1), 
	FOREIGN KEY(organization_id) REFERENCES organizations (id)
)""")
    op.execute("""CREATE INDEX ix_risk_assessments_event_id ON risk_assessments (organization_id, event_id)""")
    op.execute("""CREATE INDEX ix_risk_assessments_model_id ON risk_assessments (organization_id, model_id)""")
    op.execute("""CREATE INDEX ix_risk_assessments_timeline ON risk_assessments (organization_id, created_at, id)""")
    op.execute("""ALTER TABLE risk_assessments ENABLE ROW LEVEL SECURITY""")
    op.execute("""ALTER TABLE risk_assessments FORCE ROW LEVEL SECURITY""")
    op.execute("""CREATE POLICY tenant_scope ON risk_assessments USING (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid) WITH CHECK (organization_id = NULLIF(current_setting('sentinel.organization_id', true), '')::uuid)""")


def downgrade():
    op.drop_table("risk_assessments")
    op.drop_table("audit_refs")
    op.drop_table("approval_refs")
    op.drop_table("security_events")
    op.drop_table("benchmark_results")
    op.drop_table("agent_sessions")
    op.drop_table("users")
    op.drop_table("service_health")
    op.drop_table("research_experiments")
    op.drop_table("policy_refs")
    op.drop_table("model_metadata")
    op.drop_table("agent_refs")
    op.drop_table("organizations")
