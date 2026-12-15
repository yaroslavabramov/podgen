-- The latest change of each subject suffices for every input generation.
CREATE TABLE execution_dependency_changes (
 project_id uuid NOT NULL, subject_id uuid NOT NULL, changed_at bigint NOT NULL,
 PRIMARY KEY(project_id,subject_id),
 FOREIGN KEY(project_id,subject_id) REFERENCES artifact_revisions(project_id,revision_id)
);
CREATE INDEX execution_changed_subjects ON execution_dependency_changes(project_id,changed_at,subject_id);
CREATE INDEX dependency_revalidation_authority
 ON dependency_revalidations(project_id,acceptance_record_id,subject_id)
 WHERE acceptance_record_id IS NOT NULL;

CREATE FUNCTION mark_execution_dependencies() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE next_version bigint;
BEGIN
 -- Both ledgers insert under the project fence, then increment validity once
 -- in this transaction. An unpaired insert must err on the side of staleness.
 SELECT validity_version + 1 INTO STRICT next_version FROM projects WHERE project_id=NEW.project_id;
 IF TG_TABLE_NAME='dependency_revalidations' THEN
   INSERT INTO execution_dependency_changes VALUES (NEW.project_id,NEW.subject_id,next_version)
   ON CONFLICT(project_id,subject_id) DO UPDATE SET changed_at=EXCLUDED.changed_at;
 ELSE
   INSERT INTO execution_dependency_changes
   SELECT DISTINCT project_id,subject_id,next_version FROM dependency_revalidations
   WHERE project_id=NEW.project_id AND acceptance_record_id=NEW.acceptance_record_id
   ON CONFLICT(project_id,subject_id) DO UPDATE SET changed_at=EXCLUDED.changed_at;
 END IF;
 RETURN NULL;
END $$;
CREATE TRIGGER mark_revalidated_inputs AFTER INSERT ON dependency_revalidations
 FOR EACH ROW EXECUTE FUNCTION mark_execution_dependencies();
CREATE TRIGGER mark_revoked_inputs AFTER INSERT ON revocations
 FOR EACH ROW EXECUTE FUNCTION mark_execution_dependencies();

-- Older acceptance revocations do not record their project version. Mark only
-- revalidated subjects at the current boundary, including revoked authorities.
INSERT INTO execution_dependency_changes
 SELECT DISTINCT d.project_id,d.subject_id,p.validity_version
 FROM dependency_revalidations d JOIN projects p USING(project_id);
