"""Classify each runtime reference once and skip ordinary text normalization."""

from pathlib import Path

from alembic import op

revision = "0045_runtime_reference_walk"
down_revision = "0044_execution_dependencies"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(Path(__file__).with_suffix(".sql").read_text())


def downgrade():
    # Restore the 0025 function bodies. The projections and indexes are unchanged.
    op.execute(r"""
CREATE FUNCTION podgen_runtime_reference_kind(value json) RETURNS text
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
 SELECT CASE WHEN json_typeof(value) = 'object' THEN CASE
   WHEN ARRAY(SELECT key FROM json_object_keys(value) AS key ORDER BY key) = ARRAY['artifact_id','kind','revision_id'] THEN 'artifact'
   WHEN ARRAY(SELECT key FROM json_object_keys(value) AS key ORDER BY key) = ARRAY['record_id','record_kind'] THEN 'runtime'
   WHEN ARRAY(SELECT key FROM json_object_keys(value) AS key ORDER BY key) = ARRAY['byte_length','media_type','sha256','storage_key'] THEN 'blob'
 END END
$$;

CREATE OR REPLACE FUNCTION podgen_runtime_reference_document(document json) RETURNS json
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $function$
 SELECT regexp_replace(
   regexp_replace(document::text,
     $pattern$"(?:[^"\\]|\\.)*\\u0000(?:[^"\\]|\\.)*"([[:space:]]*:)$pattern$,
     '"__podgen_non_reference_nul_key__"\1', 'g'),
   $pattern$"(?:[^"\\]|\\.)*\\u0000(?:[^"\\]|\\.)*"$pattern$, 'null', 'g')::json
$function$;

CREATE OR REPLACE FUNCTION podgen_runtime_references(document json)
RETURNS TABLE(reference_kind text, reference json)
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
 WITH RECURSIVE tree(value) AS (
   SELECT podgen_runtime_reference_document(document)
   UNION ALL
   SELECT child.value FROM tree AS parent CROSS JOIN LATERAL (
     SELECT item.value FROM json_each(CASE
       WHEN json_typeof(parent.value) = 'object'
        AND podgen_runtime_reference_kind(parent.value) IS NULL THEN parent.value
       ELSE '{}'::json END) AS item
     UNION ALL
     SELECT item.value FROM json_array_elements(CASE
       WHEN json_typeof(parent.value) = 'array' THEN parent.value
       ELSE '[]'::json END) AS item
   ) AS child
 )
 SELECT podgen_runtime_reference_kind(value), value
 FROM tree WHERE podgen_runtime_reference_kind(value) IS NOT NULL
$$;
""")
