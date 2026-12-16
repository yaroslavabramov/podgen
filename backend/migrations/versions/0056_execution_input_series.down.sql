LOCK TABLE execution_input_points,execution_series_resources,execution_series_exceptions
 IN ACCESS EXCLUSIVE MODE;

-- Materialize each exact logical slice before releasing its shared rows.
-- Keep the original pending exceptions, including targets verified only later.
CREATE TEMP TABLE restored_input_resources ON COMMIT DROP AS SELECT * FROM execution_input_resources;
CREATE TEMP TABLE restored_binding_exceptions ON COMMIT DROP AS SELECT * FROM execution_binding_exceptions;
DROP VIEW execution_input_resources,execution_binding_exceptions,execution_unmatched_bindings;
DROP TRIGGER retire_execution_input_point ON execution_input_points;
DROP FUNCTION retire_execution_input_point();
DROP TRIGGER guard_execution_input_points ON execution_input_points;
DROP FUNCTION guard_execution_input_points();
DROP TRIGGER require_execution_input_replacement ON execution_input_points;
DROP FUNCTION require_execution_input_replacement();

TRUNCATE execution_series_resources,execution_series_exceptions;
DROP INDEX execution_point_resources;
DROP INDEX execution_live_requirements;
ALTER TABLE execution_series_resources DROP COLUMN ordinal;
ALTER TABLE execution_series_exceptions DROP COLUMN ordinal;
DROP TABLE execution_input_points;
ALTER TABLE execution_series_resources RENAME COLUMN series_id TO set_id;
ALTER TABLE execution_series_resources RENAME TO execution_input_resources;
ALTER TABLE execution_input_resources ADD FOREIGN KEY(project_id,run_id,set_id)
 REFERENCES execution_input_sets(project_id,run_id,set_id);
CREATE INDEX execution_live_requirements ON execution_input_resources
 (project_id,set_id,owner_project_id,resource_kind,purpose);
ALTER VIEW execution_unmatched_series_bindings RENAME COLUMN series_id TO set_id;
ALTER VIEW execution_unmatched_series_bindings RENAME TO execution_unmatched_bindings;
ALTER TABLE execution_series_exceptions RENAME COLUMN series_id TO set_id;
ALTER TABLE execution_series_exceptions RENAME TO execution_binding_exceptions;
ALTER TABLE execution_input_resources DISABLE TRIGGER project_binding_insert;
INSERT INTO execution_input_resources SELECT * FROM restored_input_resources;
INSERT INTO execution_binding_exceptions SELECT * FROM restored_binding_exceptions;
ALTER TABLE execution_input_resources ENABLE TRIGGER project_binding_insert;
