-- The trigger and ordered rebuilds share the same fold. The run head fences
-- revisions. A descriptor's revision records its last material change.
CREATE OR REPLACE FUNCTION project_execution_state(p_project uuid,p_run uuid,p_attempt uuid,p_step uuid,
 p_index integer,p_set uuid,p_revision bigint,p_data json) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
WITH incoming AS MATERIALIZED (
 SELECT (p_data->'attempt')::jsonb AS header,
        CASE WHEN p_index IS NOT NULL THEN (p_data->'physical')::jsonb END AS physical,
        COALESCE((p_data->'state')::jsonb,'{}'::jsonb) AS change
), base AS MATERIALIZED (
 -- Read each current descriptor by key. A legacy row seeds only its first
 -- private transition. An observation alone cannot create a physical turn.
 SELECT i.change, a.descriptor AS old_attempt, s.descriptor AS old_step,
        CASE WHEN i.header IS NULL THEN a.stage END AS prior_stage,
        COALESCE(i.header,a.descriptor,(
          SELECT to_jsonb(v) FROM evaluation_model_invocations v
          WHERE v.project_id=p_project AND v.run_id=p_run AND v.invocation_id=p_attempt
        )) AS attempt,
        CASE WHEN p_index IS NOT NULL THEN COALESCE(i.physical,s.descriptor,(
          SELECT to_jsonb(t) FROM evaluation_model_turns t
          WHERE t.project_id=p_project AND t.root_invocation_id=p_attempt AND t.invocation_id=p_step
        )) END AS step
 FROM incoming i
 LEFT JOIN execution_attempt_states a ON a.project_id=p_project AND a.run_id=p_run
   AND a.attempt_id=p_attempt
 LEFT JOIN execution_step_states s ON p_index IS NOT NULL AND s.project_id=p_project
   AND s.run_id=p_run AND s.attempt_id=p_attempt AND s.step_id=p_step
 WHERE i.header IS NOT NULL OR i.physical IS NOT NULL OR i.change<>'{}'::jsonb
), projected AS MATERIALIZED (
 SELECT old_attempt,old_step,COALESCE(prior_stage,attempt->>'stage') AS stage,
        CASE WHEN p_index IS NULL THEN attempt || change
             WHEN change ? 'status' AND attempt->>'status'<>'completed' THEN
               jsonb_set(attempt,'{status}',to_jsonb(CASE
                 WHEN change->>'status' IN ('failed','validation_failed','outcome_unknown')
                   THEN change->>'status' ELSE 'tool_running' END))
             ELSE attempt END AS next_attempt,
        step || change AS next_step
 FROM base
), changed_attempt AS (
 INSERT INTO execution_attempt_states AS a
 SELECT p_project,p_run,p_attempt,stage,next_attempt,p_revision
 FROM projected WHERE next_attempt IS DISTINCT FROM old_attempt
 ON CONFLICT(project_id,run_id,attempt_id) DO UPDATE SET
   stage=EXCLUDED.stage,descriptor=EXCLUDED.descriptor,revision=EXCLUDED.revision
 WHERE a.revision<EXCLUDED.revision
), changed_step AS (
 INSERT INTO execution_step_states AS s
 SELECT p_project,p_run,p_attempt,p_step,p_index,next_step,p_revision
 FROM projected WHERE next_step IS DISTINCT FROM old_step
 ON CONFLICT(project_id,run_id,attempt_id,step_id) DO UPDATE SET
   descriptor=EXCLUDED.descriptor,revision=EXCLUDED.revision
 WHERE s.revision<EXCLUDED.revision
)
-- Every contributing generation participates in authorization, even if its
-- observation leaves both descriptors untouched.
INSERT INTO execution_state_inputs VALUES(p_project,p_run,p_attempt,p_step,p_set)
 ON CONFLICT DO NOTHING;
END $$;
