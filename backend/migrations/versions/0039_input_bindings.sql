-- All four target tables reject UPDATE and DELETE. A matching immutable binding
-- remains true for the lifetime of this resource row, independently of access.
ALTER TABLE execution_input_resources ADD COLUMN verified_binding boolean NOT NULL DEFAULT false;

CREATE FUNCTION execution_binding_matches(r execution_input_resources) RETURNS boolean
LANGUAGE plpgsql STABLE AS $$
BEGIN
 CASE r.resource_kind
 WHEN 'artifact' THEN RETURN EXISTS (
   SELECT 1 FROM artifact_revisions a WHERE a.project_id=r.owner_project_id
   AND a.revision_id=r.identity::uuid AND a.artifact_id::text=r.binding->>'artifact_id'
   AND a.kind=r.binding->>'kind');
 WHEN 'runtime' THEN RETURN EXISTS (
   SELECT 1 FROM runtime_records n WHERE n.project_id=r.owner_project_id
   AND n.record_id=r.identity::uuid AND n.record_kind=r.binding->>'record_kind');
 WHEN 'blob' THEN RETURN EXISTS (
   SELECT 1 FROM blobs b WHERE b.project_id=r.owner_project_id AND b.storage_key=r.identity
   AND b.sha256=r.binding->>'sha256' AND b.byte_length=(r.binding->>'byte_length')::bigint
   AND b.media_type=r.binding->>'media_type');
 WHEN 'catalog' THEN RETURN EXISTS (
   SELECT 1 FROM catalog_publications c WHERE c.project_id=r.owner_project_id
   AND c.publication_id=r.identity::uuid
   AND c.config->'allowed_consumer_project_ids' ? (r.binding->>'consumer_project_id'));
 ELSE RETURN true;
 END CASE;
END $$;

CREATE FUNCTION verify_execution_input_binding() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 NEW.verified_binding := execution_binding_matches(NEW);
 RETURN NEW;
END $$;
CREATE TRIGGER verify_input_binding BEFORE INSERT OR UPDATE ON execution_input_resources
 FOR EACH ROW EXECUTE FUNCTION verify_execution_input_binding();
UPDATE execution_input_resources SET verified_binding=false;
CREATE INDEX execution_unverified_bindings ON execution_input_resources(project_id,set_id,purpose)
 WHERE NOT verified_binding;
CREATE INDEX execution_live_requirements ON execution_input_resources(project_id,set_id,owner_project_id,resource_kind,purpose);
