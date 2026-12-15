-- The run row serializes appends. Backfill while concurrent event writers wait.
LOCK TABLE episode_production_events IN SHARE ROW EXCLUSIVE MODE;
CREATE TABLE episode_milestones (
 project_id uuid NOT NULL, run_id uuid NOT NULL, revision bigint NOT NULL,
 created_at timestamptz NOT NULL, milestone text NOT NULL,
 PRIMARY KEY(project_id,run_id,revision),
 FOREIGN KEY(project_id,run_id,revision)
   REFERENCES episode_production_events(project_id,run_id,revision)
);
CREATE UNIQUE INDEX episode_milestone_first ON episode_milestones(project_id,run_id,milestone)
 WHERE milestone NOT IN ('paused','resumed','updated');

CREATE FUNCTION podgen_episode_milestone(payload jsonb, previous_desired text)
RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
 SELECT CASE
   WHEN payload->>'status'='accepted' THEN 'accepted'
   WHEN payload->>'status'='assembled' THEN 'recorded'
   WHEN payload->>'desired_state'='paused' AND previous_desired IS DISTINCT FROM 'paused' THEN 'paused'
   WHEN payload->>'desired_state'='running' AND previous_desired='paused' THEN 'resumed'
   WHEN payload->>'phase' IN ('research','materials','writing','audio')
     AND payload->>'status' IN ('running','waiting') THEN payload->>'phase'
 END
$$;

CREATE FUNCTION project_episode_milestone() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE label text;
BEGIN
 label := podgen_episode_milestone(NEW.payload, (
   SELECT payload->>'desired_state' FROM episode_production_events
    WHERE project_id=NEW.project_id AND run_id=NEW.run_id AND revision<NEW.revision
    ORDER BY revision DESC LIMIT 1
 ));
 IF label IS NULL THEN RETURN NULL; END IF;
 IF label='recorded' AND EXISTS (
   SELECT 1 FROM episode_milestones
   WHERE project_id=NEW.project_id AND run_id=NEW.run_id AND milestone='recorded'
 ) THEN label := 'updated'; END IF;
 INSERT INTO episode_milestones VALUES(NEW.project_id,NEW.run_id,NEW.revision,NEW.created_at,label)
 ON CONFLICT DO NOTHING;
 RETURN NULL;
END $$;
CREATE TRIGGER episode_activity AFTER INSERT ON episode_production_events
 FOR EACH ROW EXECUTE FUNCTION project_episode_milestone();

WITH named AS (
 SELECT project_id,run_id,revision,created_at,podgen_episode_milestone(
   payload,lag(payload->>'desired_state') OVER (PARTITION BY project_id,run_id ORDER BY revision)
 ) AS milestone FROM episode_production_events
), ranked AS (
 SELECT *,row_number() OVER (PARTITION BY project_id,run_id,milestone ORDER BY revision) AS ordinal
 FROM named WHERE milestone IS NOT NULL
)
INSERT INTO episode_milestones
 SELECT project_id,run_id,revision,created_at,
   CASE WHEN milestone='recorded' AND ordinal>1 THEN 'updated' ELSE milestone END
 FROM ranked WHERE ordinal=1 OR milestone IN ('paused','resumed','recorded');
