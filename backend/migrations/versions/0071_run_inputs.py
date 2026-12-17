"""Bind immutable inputs once per writing run. Retire derived access projections."""

from alembic import op

revision = "0071_run_inputs"
down_revision = "0070_workspace_revocation"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        DROP TRIGGER mark_revoked_inputs ON revocations;
        DROP TABLE dependency_revalidations, revalidation_privacy_links,
            execution_dependency_changes, artifact_dependencies;
        DROP FUNCTION mark_execution_dependencies();
        ALTER TABLE projects DROP COLUMN validity_version;
        ALTER TABLE invalidations DROP COLUMN validity_version;

        CREATE TABLE writing_bindings (
            project_id uuid NOT NULL,
            run_id uuid NOT NULL,
            generation bigint NOT NULL,
            owner_project_id uuid NOT NULL REFERENCES projects,
            resource_kind text NOT NULL,
            identity text NOT NULL,
            binding jsonb NOT NULL,
            PRIMARY KEY (project_id,run_id,resource_kind,identity,owner_project_id),
            FOREIGN KEY (project_id,run_id,generation)
                REFERENCES execution_input_sets(project_id,run_id,generation)
        );
        INSERT INTO writing_bindings
        SELECT DISTINCT ON (s.project_id,s.run_id,r.resource_kind,r.identity,r.owner_project_id)
            s.project_id,s.run_id,s.generation,r.owner_project_id,r.resource_kind,r.identity,r.binding
        FROM execution_input_sets s JOIN execution_input_resources r USING(project_id,set_id)
        WHERE r.read_required AND r.purpose='evaluation' AND r.resource_kind<>'membership'
        ORDER BY s.project_id,s.run_id,r.resource_kind,r.identity,r.owner_project_id,s.generation;

        DROP VIEW execution_unmatched_bindings, execution_unmatched_series_bindings,
            execution_binding_exceptions, execution_input_resources;
        DROP TABLE execution_series_exceptions, execution_series_resources,
            execution_input_points, execution_input_expansions;
        DROP FUNCTION guard_execution_input_points(), require_execution_input_replacement(),
            retire_execution_input_point(), project_execution_binding_exceptions();

        CREATE VIEW execution_input_resources AS
            SELECT i.project_id,i.set_id,b.owner_project_id,b.resource_kind,b.identity,b.binding
            FROM execution_input_sets i JOIN writing_bindings b USING(project_id,run_id)
            WHERE b.generation<=i.generation;
    """)


def downgrade():
    raise RuntimeError("The removed authorization projections cannot be restored.")
