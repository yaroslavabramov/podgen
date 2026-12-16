LOCK TABLE execution_input_sets,execution_input_resources,execution_binding_exceptions
 IN ACCESS EXCLUSIVE MODE;

-- Every resource belongs to exactly one point of an append-only series. A
-- point remains an FK target while any later set still depends on its rows.
-- Ordinals are local to one series, independent of the manifest generation.
CREATE TABLE execution_input_points (
 project_id uuid NOT NULL,run_id uuid NOT NULL,set_id uuid NOT NULL,
 series_id uuid NOT NULL,ordinal bigint NOT NULL CHECK (ordinal>=0),
 active boolean NOT NULL DEFAULT true,
 PRIMARY KEY(project_id,run_id,series_id,ordinal),
 FOREIGN KEY(project_id,run_id,set_id) REFERENCES execution_input_sets(project_id,run_id,set_id)
);
CREATE UNIQUE INDEX execution_active_input_set ON execution_input_points(project_id,set_id) WHERE active;
CREATE INDEX execution_active_input_series ON execution_input_points(project_id,run_id,series_id,ordinal)
 WHERE active;

-- Preserve each pre-existing set as an independent series. No legacy row is
-- recomputed or presumed to be a valid prefix of another set.
INSERT INTO execution_input_points(project_id,run_id,set_id,series_id,ordinal)
 SELECT project_id,run_id,set_id,set_id,0 FROM execution_input_sets;

ALTER TABLE execution_input_resources RENAME TO execution_series_resources;
ALTER TABLE execution_series_resources RENAME COLUMN set_id TO series_id;
ALTER TABLE execution_series_resources ADD COLUMN ordinal bigint NOT NULL DEFAULT 0;
ALTER TABLE execution_series_resources
 DROP CONSTRAINT execution_input_resources_project_id_run_id_set_id_fkey,
 ADD FOREIGN KEY(project_id,run_id,series_id,ordinal)
 REFERENCES execution_input_points(project_id,run_id,series_id,ordinal) ON DELETE CASCADE;
CREATE INDEX execution_point_resources ON execution_series_resources(project_id,run_id,series_id,ordinal);
DROP INDEX execution_live_requirements;
CREATE INDEX execution_live_requirements ON execution_series_resources
 (project_id,run_id,series_id,owner_project_id,resource_kind,ordinal,purpose);

-- Keep validation and exception maintenance on the physical insert batch.
-- A target which arrives later can still resolve the exception on a live read.
ALTER VIEW execution_unmatched_bindings RENAME TO execution_unmatched_series_bindings;
ALTER VIEW execution_unmatched_series_bindings RENAME COLUMN set_id TO series_id;
ALTER TABLE execution_binding_exceptions RENAME TO execution_series_exceptions;
ALTER TABLE execution_series_exceptions RENAME COLUMN set_id TO series_id;
ALTER TABLE execution_series_exceptions ADD COLUMN ordinal bigint NOT NULL DEFAULT 0;

CREATE OR REPLACE FUNCTION project_execution_binding_exceptions() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP <> 'INSERT' THEN
   DELETE FROM execution_series_exceptions e USING old_rows r
   WHERE (e.project_id,e.run_id,e.series_id,e.purpose,e.resource_kind,e.owner_project_id,e.identity)
       = (r.project_id,r.run_id,r.series_id,r.purpose,r.resource_kind,r.owner_project_id,r.identity);
 END IF;
 IF TG_OP <> 'DELETE' THEN
   INSERT INTO execution_series_exceptions
   SELECT r.project_id,r.run_id,r.series_id,r.purpose,r.resource_kind,r.owner_project_id,r.identity,r.ordinal
   FROM new_rows r WHERE {unmatched};
 END IF;
 RETURN NULL;
END $$;

-- The same indexed relation serves forward checks and reverse privacy edges.
-- Keep it independent of the disposable freshness stamp, including when that
-- stamp is missing and a withdrawal races with the next repair.
CREATE VIEW execution_input_resources AS
 SELECT p.project_id,p.run_id,p.set_id,r.purpose,r.resource_kind,r.owner_project_id,r.identity,
        r.binding,r.read_required,r.privacy_required
 FROM execution_input_points p JOIN execution_series_resources r USING(project_id,run_id,series_id)
 WHERE p.active AND r.ordinal<=p.ordinal;

CREATE VIEW execution_binding_exceptions AS
 SELECT p.project_id,p.run_id,p.set_id,e.purpose,e.resource_kind,e.owner_project_id,e.identity
 FROM execution_series_exceptions e JOIN execution_input_points p USING(project_id,run_id,series_id)
 WHERE p.active AND e.ordinal<=p.ordinal;

CREATE VIEW execution_unmatched_bindings AS
 SELECT p.project_id,p.run_id,p.set_id,r.purpose,r.resource_kind,r.owner_project_id,r.identity
 FROM execution_unmatched_series_bindings b JOIN execution_series_resources r
 USING(project_id,run_id,series_id,purpose,resource_kind,owner_project_id,identity)
 JOIN execution_input_points p USING(project_id,run_id,series_id)
 WHERE p.active AND r.ordinal<=p.ordinal;

-- Retiring a point can only release a suffix beyond the last live consumer.
-- Interior points still supply immutable rows to their successors.
CREATE FUNCTION retire_execution_input_point() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 DELETE FROM execution_input_points
 WHERE project_id=OLD.project_id AND run_id=OLD.run_id AND series_id=OLD.series_id
   AND ordinal>COALESCE((
     SELECT ordinal FROM execution_input_points
     WHERE project_id=OLD.project_id AND run_id=OLD.run_id AND series_id=OLD.series_id AND active
     ORDER BY ordinal DESC LIMIT 1
   ),-1);
 RETURN NULL;
END $$;
CREATE TRIGGER retire_execution_input_point AFTER UPDATE OF active ON execution_input_points
 FOR EACH ROW WHEN (OLD.active AND NOT NEW.active) EXECUTE FUNCTION retire_execution_input_point();

-- The invoker of a repair needs DELETE for the cleanup above. A direct
-- delete must never cascade through a point still supplying a live slice.
CREATE FUNCTION guard_execution_input_points() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS (
   SELECT 1 FROM removed p WHERE p.active OR EXISTS (
     SELECT 1 FROM execution_input_points q
     WHERE q.project_id=p.project_id AND q.run_id=p.run_id AND q.series_id=p.series_id
       AND q.active AND q.ordinal>p.ordinal
   )
 ) THEN
   RAISE EXCEPTION 'execution input point still in use' USING ERRCODE='23503';
 END IF;
 RETURN NULL;
END $$;
CREATE TRIGGER guard_execution_input_points AFTER DELETE ON execution_input_points
 REFERENCING OLD TABLE AS removed FOR EACH STATEMENT EXECUTE FUNCTION guard_execution_input_points();

-- A rebuild may temporarily detach one set inside the writer's transaction.
-- At commit it needs a fresh point. A retired prefix cannot be reactivated.
CREATE FUNCTION require_execution_input_replacement() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.active OR NOT EXISTS (
   SELECT 1 FROM execution_input_points
   WHERE project_id=OLD.project_id AND run_id=OLD.run_id AND set_id=OLD.set_id AND active
 ) THEN
   RAISE EXCEPTION 'execution input point requires a replacement' USING ERRCODE='23503';
 END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER require_execution_input_replacement AFTER UPDATE OF active ON execution_input_points
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.active<>OLD.active)
 EXECUTE FUNCTION require_execution_input_replacement();
