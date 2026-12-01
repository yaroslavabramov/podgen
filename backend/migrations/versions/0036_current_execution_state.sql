CREATE TABLE execution_attempt_states (
 project_id uuid NOT NULL, run_id uuid NOT NULL, attempt_id uuid NOT NULL,
 stage text NOT NULL, descriptor jsonb NOT NULL, revision bigint NOT NULL,
 PRIMARY KEY(project_id,run_id,attempt_id),
 FOREIGN KEY(project_id,run_id) REFERENCES evaluation_writing_runs(project_id,run_id)
);
CREATE INDEX execution_attempt_states_stage ON execution_attempt_states(project_id,run_id,stage);
CREATE TABLE execution_step_states (
 project_id uuid NOT NULL, run_id uuid NOT NULL, attempt_id uuid NOT NULL,
 step_id uuid NOT NULL, step_index integer NOT NULL, descriptor jsonb NOT NULL,
 revision bigint NOT NULL,
 PRIMARY KEY(project_id,run_id,attempt_id,step_id),
 FOREIGN KEY(project_id,run_id) REFERENCES evaluation_writing_runs(project_id,run_id)
);

CREATE INDEX execution_step_states_turn ON execution_step_states(project_id,run_id,attempt_id,step_index);

CREATE TABLE execution_state_inputs (
 project_id uuid NOT NULL, run_id uuid NOT NULL, attempt_id uuid NOT NULL,
 step_id uuid, input_set_id uuid NOT NULL,
 UNIQUE NULLS NOT DISTINCT(project_id,run_id,attempt_id,step_id,input_set_id),
 FOREIGN KEY(project_id,run_id,input_set_id)
  REFERENCES execution_input_sets(project_id,run_id,set_id)
);

CREATE FUNCTION project_execution_state(p_project uuid,p_run uuid,p_attempt uuid,p_step uuid,
 p_index integer,p_set uuid,p_revision bigint,p_data json) RETURNS void LANGUAGE plpgsql AS $$
DECLARE header jsonb; physical jsonb; change jsonb; status text;
BEGIN
 INSERT INTO execution_state_inputs VALUES(p_project,p_run,p_attempt,p_step,p_set)
  ON CONFLICT DO NOTHING;
 header := p_data->'attempt';
 change := COALESCE((p_data->'state')::jsonb,'{}'::jsonb);
 IF header IS NULL AND p_data->'physical' IS NULL AND change='{}'::jsonb THEN
  RETURN;
 END IF;
 IF header IS NOT NULL THEN
  INSERT INTO execution_attempt_states VALUES(p_project,p_run,p_attempt,
   header->>'stage',header,p_revision)
  ON CONFLICT(project_id,run_id,attempt_id) DO UPDATE SET
   stage=EXCLUDED.stage,descriptor=EXCLUDED.descriptor,revision=EXCLUDED.revision;
 ELSIF NOT EXISTS(SELECT 1 FROM execution_attempt_states
   WHERE project_id=p_project AND run_id=p_run AND attempt_id=p_attempt) THEN
  INSERT INTO execution_attempt_states
   SELECT p_project,p_run,p_attempt,i.stage,to_jsonb(i),p_revision
   FROM evaluation_model_invocations i WHERE i.project_id=p_project
    AND i.run_id=p_run AND i.invocation_id=p_attempt ON CONFLICT DO NOTHING;
 END IF;
 IF p_index IS NULL AND change<>'{}'::jsonb THEN
  UPDATE execution_attempt_states SET descriptor=descriptor||change,revision=p_revision
   WHERE project_id=p_project AND run_id=p_run AND attempt_id=p_attempt
    AND descriptor IS DISTINCT FROM descriptor||change;
 ELSIF change ? 'status' THEN
  status := change->>'status';
  UPDATE execution_attempt_states SET descriptor=jsonb_set(descriptor,'{status}',
   to_jsonb(CASE WHEN status IN ('failed','validation_failed','outcome_unknown')
    THEN status ELSE 'tool_running' END)),revision=p_revision
   WHERE project_id=p_project AND run_id=p_run AND attempt_id=p_attempt
    AND descriptor->>'status'<>'completed';
 END IF;
 IF p_index IS NOT NULL THEN
  physical := p_data->'physical';
  IF physical IS NOT NULL THEN
   INSERT INTO execution_step_states VALUES(p_project,p_run,p_attempt,
    p_step,p_index,physical,p_revision)
   ON CONFLICT(project_id,run_id,attempt_id,step_id) DO UPDATE SET
    descriptor=EXCLUDED.descriptor,revision=EXCLUDED.revision;
  ELSIF NOT EXISTS(SELECT 1 FROM execution_step_states WHERE project_id=p_project
   AND run_id=p_run AND attempt_id=p_attempt AND step_id=p_step) THEN
   INSERT INTO execution_step_states
    SELECT p_project,p_run,p_attempt,p_step,p_index,to_jsonb(t),p_revision
    FROM evaluation_model_turns t WHERE t.project_id=p_project
     AND t.root_invocation_id=p_attempt AND t.invocation_id=p_step ON CONFLICT DO NOTHING;
  END IF;
  UPDATE execution_step_states SET descriptor=descriptor||change,revision=p_revision
   WHERE project_id=p_project AND run_id=p_run AND attempt_id=p_attempt AND step_id=p_step;
 END IF;
END $$;

-- Replay once in per-run revision order; historical bytes remain untouched.
DO $$ DECLARE e record; BEGIN
 FOR e IN SELECT project_id,run_id,attempt_id,step_id,step_index,input_set_id,revision,data
  FROM execution_entries ORDER BY project_id,run_id,revision LOOP
  PERFORM project_execution_state(e.project_id,e.run_id,e.attempt_id,e.step_id,
   e.step_index,e.input_set_id,e.revision,e.data);
 END LOOP;
END $$;
CREATE FUNCTION maintain_execution_state() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN PERFORM project_execution_state(NEW.project_id,NEW.run_id,NEW.attempt_id,NEW.step_id,
 NEW.step_index,NEW.input_set_id,NEW.revision,NEW.data); RETURN NEW; END $$;
CREATE TRIGGER execution_current_state AFTER INSERT ON execution_entries
 FOR EACH ROW EXECUTE FUNCTION maintain_execution_state();
