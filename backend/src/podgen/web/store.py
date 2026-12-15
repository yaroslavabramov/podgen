"""Bounded project-scoped UI queries and optimistic writes; no provider calls here."""

from uuid import uuid4

from podgen.domain.canonical import digest
from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.persistence.database import json_text, one, query
from podgen.persistence.project_access import require_evaluation


class WebStore:
    def __init__(self, repo, project):
        self.repo, self.project = repo, project

    def authorize(self, tx, *, write=False):
        require_evaluation(self.repo, tx, self.project, write=write)

    def shows(self):
        with self.repo.database.read_transaction() as tx:
            self.authorize(tx)
            rows = query(
                tx,
                """SELECT s.show_id id,s.revision,r.payload FROM web_shows s
              JOIN web_show_revisions r USING(project_id,show_id,revision)
              WHERE s.project_id=:p AND s.actor_id=:a ORDER BY s.updated_at DESC LIMIT 200""",
                p=self.project,
                a=self.repo.actor_id,
            ).mappings()
            return [dict(row["payload"], id=str(row["id"]), revision=row["revision"]) for row in rows]

    def show(self, identity, tx=None):
        if tx is None:
            with self.repo.database.read_transaction() as connection:
                return self.show(identity, connection)
        self.authorize(tx)
        row = one(
            tx,
            """SELECT s.revision,r.payload FROM web_shows s
          JOIN web_show_revisions r USING(project_id,show_id,revision)
          WHERE s.project_id=:p AND s.show_id=:s AND s.actor_id=:a""",
            p=self.project,
            s=identity,
            a=self.repo.actor_id,
        )
        if row is None:
            raise AccessDenied()
        return dict(row["payload"], id=str(identity), revision=row["revision"])

    def save_show(self, value, identity=None, expected=None):
        identity = identity or uuid4()
        with self.repo.database.transaction() as tx:
            self.authorize(tx, write=True)
            if expected is None:
                query(
                    tx,
                    "SELECT pg_advisory_xact_lock(hashtextextended(:key,0))",
                    key=f"web-show-catalog:{self.project}:{self.repo.actor_id}",
                )
                query(
                    tx,
                    "SELECT pg_advisory_xact_lock(hashtextextended(:key,0))",
                    key=f"web-show:{self.project}:{identity}",
                )
                previous = one(
                    tx,
                    """SELECT actor_id FROM web_shows
                    WHERE project_id=:p AND show_id=:s""",
                    p=self.project,
                    s=identity,
                )
                if previous:
                    saved = self.show(identity, tx)
                    if previous["actor_id"] != self.repo.actor_id or any(
                        saved.get(k) != v for k, v in value.items()
                    ):
                        raise Conflict("show_id_reused_with_different_input")
                    return saved
                count = one(
                    tx,
                    """SELECT count(*) n FROM (SELECT 1 FROM web_shows
                  WHERE project_id=:p AND actor_id=:a LIMIT 200) limited""",
                    p=self.project,
                    a=self.repo.actor_id,
                )["n"]
                if count >= 200:
                    raise ContractError("show_catalog_limit_reached")
                query(
                    tx,
                    """INSERT INTO web_shows(project_id,show_id,actor_id,revision)
                  VALUES(:p,:s,:a,1)""",
                    p=self.project,
                    s=identity,
                    a=self.repo.actor_id,
                )
                revision = 1
            else:
                self.show(identity, tx)
                changed = one(
                    tx,
                    """UPDATE web_shows SET revision=revision+1,updated_at=now()
                  WHERE project_id=:p AND show_id=:s AND actor_id=:a AND revision=:v RETURNING revision""",
                    p=self.project,
                    s=identity,
                    a=self.repo.actor_id,
                    v=expected,
                )
                if changed is None:
                    raise Conflict("show_changed_reload_before_saving")
                revision = changed["revision"]
            query(
                tx,
                """INSERT INTO web_show_revisions(project_id,show_id,revision,payload)
              VALUES(:p,:s,:v,CAST(:payload AS jsonb))""",
                p=self.project,
                s=identity,
                v=revision,
                payload=json_text(value),
            )
        return self.show(identity)

    def episode_rows(self, *, before=None, limit=50, identity=None, show=None, category="all", search=""):
        with self.repo.database.read_transaction() as tx:
            self.authorize(tx)
            rows = query(
                tx,
                """WITH locked AS MATERIALIZED (
                SELECT DISTINCT (classid::bigint << 32) | objid::bigint AS key FROM pg_locks
                WHERE locktype='advisory' AND granted AND objsubid=1
                  AND database=(SELECT oid FROM pg_database WHERE datname=current_database())
              )
              SELECT r.run_id,r.revision,r.status,r.phase,r.desired_state,
                r.configuration->>'topic' topic,r.configuration->>'output_language' language,
                r.configuration->>'format' format,r.configuration->>'target_seconds' target_seconds,
                r.created_at,r.updated_at,r.progress->>'error_code' error_code,
                r.progress->'audio_acceptance' acceptance,
                coalesce(r.progress->'audio_verification'->>'contract'='episode-audio-verification/3',false) verified_audio,
                w.show_id,w.show_revision,coalesce(w.archived,false) archived,
                j.command_id,j.operation,j.status command_status,j.error_code command_error,
                (coalesce(j.status IN ('queued','running'),false) OR runner.key IS NOT NULL) active
              FROM episode_production_runs r LEFT JOIN web_episodes w USING(project_id,run_id)
              LEFT JOIN LATERAL (SELECT command_id,operation,status,error_code FROM web_commands c
                WHERE c.project_id=r.project_id AND c.run_id=r.run_id AND c.actor_id=:a
                ORDER BY c.created_at DESC,c.command_id DESC LIMIT 1) j ON true
              LEFT JOIN locked runner ON runner.key=hashtextextended(
                'episode-production:' || r.project_id::text || ':' || r.run_id::text,0)
              WHERE r.project_id=:p AND r.actor_id=:a
                AND (CAST(:identity AS uuid) IS NULL OR r.run_id=CAST(:identity AS uuid))
                AND (CAST(:before AS uuid) IS NULL OR (r.created_at,r.run_id)<
                  (SELECT cr.created_at,cr.run_id FROM episode_production_runs cr
                   WHERE cr.project_id=:p AND cr.actor_id=:a AND cr.run_id=CAST(:before AS uuid)))
                AND (CAST(:show AS uuid) IS NULL OR w.show_id=CAST(:show AS uuid))
                AND (:search='' OR strpos(lower(r.configuration->>'topic'),lower(:search))>0)
                AND (CAST(:identity AS uuid) IS NOT NULL OR CASE :category
                  WHEN 'archived' THEN coalesce(w.archived,false)
                  WHEN 'needs' THEN NOT coalesce(w.archived,false) AND r.status<>'accepted' AND
                    ((r.status='assembled' AND r.progress->'audio_verification'->>'contract'='episode-audio-verification/3') OR j.status IN ('failed','interrupted'))
                  WHEN 'live' THEN NOT coalesce(w.archived,false) AND (coalesce(j.status IN ('queued','running'),false) OR runner.key IS NOT NULL) AND r.status NOT IN ('accepted','assembled')
                  WHEN 'accepted' THEN NOT coalesce(w.archived,false) AND r.status='accepted'
                  WHEN 'stopped' THEN NOT coalesce(w.archived,false) AND
                    r.status NOT IN ('accepted','assembled','prepared') AND NOT (coalesce(j.status IN ('queued','running'),false) OR runner.key IS NOT NULL)
                  ELSE NOT coalesce(w.archived,false) END)
              ORDER BY r.created_at DESC,r.run_id DESC LIMIT :lim""",
                p=self.project,
                a=self.repo.actor_id,
                identity=str(identity) if identity else None,
                before=before,
                lim=limit,
                show=str(show) if show else None,
                category=category,
                search=search,
            ).mappings()
            return [dict(row) for row in rows]

    def archive(self, identity, archived):
        with self.repo.database.transaction() as tx:
            self.authorize(tx, write=True)
            row = one(
                tx,
                """UPDATE web_episodes SET archived=:archived
              WHERE project_id=:p AND run_id=:r AND actor_id=:a RETURNING run_id""",
                p=self.project,
                r=identity,
                a=self.repo.actor_id,
                archived=archived,
            )
            if row is None:
                raise Conflict("only_show_episodes_can_be_archived")

    def enqueue(self, command_id, run_id, operation, payload, *, tx=None):
        if tx is None:
            with self.repo.database.transaction() as connection:
                return self.enqueue(command_id, run_id, operation, payload, tx=connection)
        self.authorize(tx, write=True)
        fingerprint = digest(dict(run_id=str(run_id), operation=operation, payload=payload))
        # A transaction lock serializes competing submissions before the unique active-job constraint.
        query(
            tx,
            "SELECT pg_advisory_xact_lock(hashtextextended(:key,0))",
            key=f"web-command:{self.project}:{run_id}",
        )
        previous = one(
            tx,
            "SELECT * FROM web_commands WHERE project_id=:p AND command_id=:id",
            p=self.project,
            id=command_id,
        )
        if previous:
            if previous["actor_id"] != self.repo.actor_id or previous["fingerprint"] != fingerprint:
                raise Conflict("command_id_reused_with_different_input")
            return dict(previous)
        if one(
            tx,
            """SELECT 1 FROM web_commands WHERE project_id=:p AND run_id=:r
            AND status IN ('queued','running')""",
            p=self.project,
            r=run_id,
        ):
            raise Conflict("episode_command_already_pending")
        return dict(
            one(
                tx,
                """INSERT INTO web_commands
          (project_id,command_id,actor_id,run_id,operation,payload,fingerprint)
          VALUES(:p,:id,:a,:r,:op,CAST(:payload AS jsonb),:hash) RETURNING *""",
                p=self.project,
                id=command_id,
                a=self.repo.actor_id,
                r=run_id,
                op=operation,
                payload=json_text(payload),
                hash=fingerprint,
            )
        )

    def history(self, identity, before=9223372036854775807):
        with self.repo.database.read_transaction() as tx:
            self.authorize(tx)
            # Preserve the distinction between an empty page and an inaccessible run.
            rows = (
                query(
                    tx,
                    """SELECT page.* FROM episode_production_runs r
                LEFT JOIN LATERAL (
                    SELECT revision,created_at,milestone FROM episode_milestones
                    WHERE project_id=r.project_id AND run_id=r.run_id AND revision<:before
                    ORDER BY revision DESC LIMIT 100
                ) page ON true
                WHERE r.project_id=:p AND r.run_id=:r AND r.actor_id=:actor
                ORDER BY page.revision DESC""",
                    p=self.project,
                    r=identity,
                    actor=self.repo.actor_id,
                    before=before,
                )
                .mappings()
                .all()
            )
            if not rows:
                raise AccessDenied()
            return [dict(row) for row in rows if row["revision"] is not None]
