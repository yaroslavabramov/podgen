"""A step can cite the run's inputs and earlier writing records in the same run."""

from podgen.domain.errors import AccessDenied, ContractError
from podgen.persistence.database import json_text
from podgen.persistence.project_access import allows_private, member_sql


def selection(repo, project, command, references):
    params = dict(p=project, actor=repo.actor_id, r=command.run_id, last_input_id=command.last_input_id)
    bound = "true"
    if references:
        params["sources"] = json_text([ref.model_dump(mode="json") for ref in references])
        bound = """NOT EXISTS (
            SELECT FROM jsonb_array_elements(CAST(:sources AS jsonb)) AS requested(ref)
            WHERE NOT EXISTS (
                SELECT FROM writing_inputs b
                WHERE b.project_id=:p AND b.run_id=:r AND b.id<=s.id
                  AND b.identity=coalesce(ref->>'record_id',ref->>'revision_id',ref->>'storage_key')
                  AND b.binding=ref
            ) AND NOT EXISTS (
                SELECT FROM writing_records c JOIN execution_entries e USING(project_id,entry_id)
                WHERE c.project_id=:p AND e.run_id=:r AND c.record_id=(ref->>'record_id')::uuid
                  AND c.record_kind=ref->>'record_kind'
            )
        )"""
    sql = f"""member AS MATERIALIZED ({member_sql(repo, project, pinned=True)}), basis AS (
        SELECT m.role AS member_role, {bound} AS bound
        FROM evaluation_writing_runs r
        JOIN writing_inputs s USING(project_id,run_id)
        CROSS JOIN member m
        WHERE r.project_id=:p AND r.run_id=:r AND r.actor_id=:actor AND s.id=:last_input_id
        FOR UPDATE OF r)"""
    return sql, params


def verify(repo, row):
    if not allows_private(row["member_role"]):
        raise AccessDenied()
    if not row["bound"]:
        raise ContractError("unbound_private_checkpoint_source")
