-- Normalize unrelated NUL escapes exactly as before. Ordinary documents have
-- no need for two full regular-expression scans, including in expression indexes.
CREATE OR REPLACE FUNCTION podgen_runtime_reference_document(document json) RETURNS json
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $function$
 SELECT CASE WHEN strpos(document::text, $nul$\u0000$nul$) = 0 THEN document
 ELSE regexp_replace(
   regexp_replace(document::text,
     $pattern$"(?:[^"\\]|\\.)*\\u0000(?:[^"\\]|\\.)*"([[:space:]]*:)$pattern$,
     '"__podgen_non_reference_nul_key__"\1', 'g'),
   $pattern$"(?:[^"\\]|\\.)*\\u0000(?:[^"\\]|\\.)*"$pattern$, 'null', 'g')::json END
$function$;

-- Start with an array to visit the root under exactly the same shape rule as descendants.
-- Keep the original json tokens and their duplicate keys, never round-trip through jsonb.
CREATE OR REPLACE FUNCTION podgen_runtime_references(document json)
RETURNS TABLE(reference_kind text, reference json)
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
 WITH RECURSIVE tree(value, kind) AS (
   SELECT json_build_array(podgen_runtime_reference_document(document)), NULL::text
   UNION ALL
   SELECT child.value, CASE WHEN json_typeof(child.value) = 'object' THEN
     CASE ARRAY(SELECT key FROM json_object_keys(child.value) AS key ORDER BY key)
       WHEN ARRAY['artifact_id','kind','revision_id'] THEN 'artifact'
       WHEN ARRAY['record_id','record_kind'] THEN 'runtime'
       WHEN ARRAY['byte_length','media_type','sha256','storage_key'] THEN 'blob'
     END
   END
   FROM tree AS parent CROSS JOIN LATERAL (
     SELECT item.value FROM json_each(CASE WHEN json_typeof(parent.value) = 'object'
       THEN parent.value ELSE '{}'::json END) AS item
     UNION ALL
     SELECT item.value FROM json_array_elements(CASE WHEN json_typeof(parent.value) = 'array'
       THEN parent.value ELSE '[]'::json END) AS item
   ) AS child
   WHERE parent.kind IS NULL AND json_typeof(child.value) IN ('array', 'object')
 )
 SELECT kind, value FROM tree WHERE kind IS NOT NULL
$$;
DROP FUNCTION podgen_runtime_reference_kind(json);
