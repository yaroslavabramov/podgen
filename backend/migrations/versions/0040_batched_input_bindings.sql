LOCK TABLE execution_input_resources IN ACCESS EXCLUSIVE MODE;

-- These target tables reject UPDATE and DELETE. Only a missing or mismatched
-- target can need another identity lookup after publication.
CREATE VIEW execution_unmatched_bindings AS
SELECT r.project_id,r.run_id,r.set_id,r.purpose,r.resource_kind,r.owner_project_id,r.identity
FROM execution_input_resources r WHERE CASE r.resource_kind
 WHEN 'artifact' THEN NOT EXISTS (
   SELECT 1 FROM artifact_revisions a WHERE a.project_id=r.owner_project_id
   AND a.revision_id=r.identity::uuid AND a.artifact_id::text=r.binding->>'artifact_id'
   AND a.kind=r.binding->>'kind')
 WHEN 'runtime' THEN NOT EXISTS (
   SELECT 1 FROM runtime_records n WHERE n.project_id=r.owner_project_id
   AND n.record_id=r.identity::uuid AND n.record_kind=r.binding->>'record_kind')
 WHEN 'blob' THEN NOT EXISTS (
   SELECT 1 FROM blobs b WHERE b.project_id=r.owner_project_id AND b.storage_key=r.identity
   AND b.sha256=r.binding->>'sha256' AND b.byte_length=(r.binding->>'byte_length')::bigint
   AND b.media_type=r.binding->>'media_type')
 WHEN 'catalog' THEN NOT EXISTS (
   SELECT 1 FROM catalog_publications c WHERE c.project_id=r.owner_project_id
   AND c.publication_id=r.identity::uuid
   AND c.config->'allowed_consumer_project_ids' ? (r.binding->>'consumer_project_id'))
 ELSE false END;

CREATE TABLE execution_binding_exceptions (
 project_id uuid NOT NULL,run_id uuid NOT NULL,set_id uuid NOT NULL,purpose text NOT NULL,
 resource_kind text NOT NULL,owner_project_id uuid NOT NULL,identity text NOT NULL,
 PRIMARY KEY(project_id,set_id,purpose,resource_kind,owner_project_id,identity,run_id)
);
CREATE FUNCTION project_execution_binding_exceptions() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP <> 'INSERT' THEN
   DELETE FROM execution_binding_exceptions e USING old_rows r
   WHERE (e.project_id,e.run_id,e.set_id,e.purpose,e.resource_kind,e.owner_project_id,e.identity)
       = (r.project_id,r.run_id,r.set_id,r.purpose,r.resource_kind,r.owner_project_id,r.identity);
 END IF;
 IF TG_OP <> 'DELETE' THEN
   INSERT INTO execution_binding_exceptions
   SELECT b.* FROM new_rows r JOIN execution_unmatched_bindings b
   USING (project_id,run_id,set_id,purpose,resource_kind,owner_project_id,identity);
 END IF;
 RETURN NULL;
END $$;
CREATE TRIGGER project_binding_insert AFTER INSERT ON execution_input_resources
 REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION project_execution_binding_exceptions();
CREATE TRIGGER project_binding_update AFTER UPDATE ON execution_input_resources
 REFERENCING OLD TABLE AS old_rows NEW TABLE AS new_rows
 FOR EACH STATEMENT EXECUTE FUNCTION project_execution_binding_exceptions();
CREATE TRIGGER project_binding_delete AFTER DELETE ON execution_input_resources
 REFERENCING OLD TABLE AS old_rows FOR EACH STATEMENT EXECUTE FUNCTION project_execution_binding_exceptions();

-- 0039 already authenticated every matching immutable target. Carry the few
-- unresolved candidates forward, including any target that arrived later.
INSERT INTO execution_binding_exceptions
 SELECT project_id,run_id,set_id,purpose,resource_kind,owner_project_id,identity
 FROM execution_input_resources WHERE NOT verified_binding;
DROP TRIGGER verify_input_binding ON execution_input_resources;
DROP FUNCTION verify_execution_input_binding();
ALTER TABLE execution_input_resources DROP COLUMN verified_binding;
DROP FUNCTION execution_binding_matches(execution_input_resources);
