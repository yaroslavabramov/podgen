"""Bounded project-scoped UI queries and optimistic writes; no provider calls here."""

from uuid import uuid4

from podgen.domain.canonical import digest
from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.persistence.database import json_text, one, query, read_only

from . import library
from .identity import access, audit


class WebStore:
    def __init__(self, repo, project, *, grant=None, funding=None):
        if grant and (grant.project_id, grant.actor_id) != (project, repo.actor_id):
            raise AccessDenied()
        self.repo, self.project = repo, project
        self.grant, self.funding = grant, funding
        self.hosted = grant is not None
        self.initiator_id = grant.account_id if grant else None
        self.grant_revision = grant.revision if grant else None

    def authorize(self, tx, *, write=False, spend=False, manage=False):
        if self.repo.purpose != "evaluation":
            raise AccessDenied()
        if self.hosted:
            access.authorize(tx, self.grant, write=write, spend=spend, manage=manage)
        elif manage or not access.local_executor(
            tx, self.project, self.repo.actor_id, lock=(write or spend) and not read_only(tx)
        ):
            raise AccessDenied()

    def validate_installation(self):
        if self.hosted:
            raise AccessDenied()
        self.check_access()

    def check_access(self, *, write=False, spend=False):
        with self.repo.database.read_transaction() as tx:
            self.authorize(tx, write=write, spend=spend)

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
            params = dict(p=self.project, s=identity, a=self.repo.actor_id)
            if expected is None:
                # Serialize creation only. Replaying an older create must compare revision 1,
                # even after an editor has changed the show.
                query(
                    tx,
                    "SELECT pg_advisory_xact_lock(hashtextextended(:key,0))",
                    key=f"web-show-catalog:{self.project}:{self.repo.actor_id}",
                )
                previous = one(
                    tx,
                    """SELECT s.actor_id,r.payload,r.initiator_id FROM web_shows s
                    JOIN web_show_revisions r USING(project_id,show_id)
                    WHERE s.project_id=:p AND s.show_id=:s AND r.revision=1""",
                    **params,
                )
                if previous:
                    if (
                        previous["actor_id"] != self.repo.actor_id
                        or previous["initiator_id"] != self.initiator_id
                        or previous["payload"] != value
                    ):
                        raise Conflict("show_id_reused_with_different_input")
                    return dict(value, id=str(identity), revision=1)
                if one(
                    tx,
                    """SELECT 1 FROM web_shows WHERE project_id=:p AND actor_id=:a
                    OFFSET 199 LIMIT 1""",
                    **params,
                ):
                    raise ContractError("show_catalog_limit_reached")
                query(
                    tx,
                    """INSERT INTO web_shows(project_id,show_id,actor_id,revision)
                    VALUES(:p,:s,:a,1)""",
                    **params,
                )
                revision = 1
            else:
                changed = one(
                    tx,
                    """UPDATE web_shows SET revision=revision+1,updated_at=now()
                    WHERE project_id=:p AND show_id=:s AND actor_id=:a AND revision=:v RETURNING revision""",
                    **params,
                    v=expected,
                )
                if changed is None:
                    self.show(identity, tx)
                    raise Conflict("show_changed_reload_before_saving")
                revision = changed["revision"]
            query(
                tx,
                """INSERT INTO web_show_revisions(project_id,show_id,revision,payload,initiator_id)
                    VALUES(:p,:s,:v,CAST(:payload AS jsonb),:initiator)""",
                **params,
                v=revision,
                payload=json_text(value),
                initiator=self.initiator_id,
            )
        return dict(value, id=str(identity), revision=revision)

    def episode_rows(self, *, before=None, limit=50, identity=None, show=None, category="all", search=""):
        with self.repo.database.read_transaction() as tx:
            self.authorize(tx)
            return library.page(
                tx,
                self.project,
                self.repo.actor_id,
                identity=identity,
                limit=limit,
                before=before,
                show=show,
                category=category,
                search=search,
            )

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
                if self.hosted:
                    raise AccessDenied()
                raise Conflict("only_show_episodes_can_be_archived")
            audit.record(tx, self, "archive" if archived else "restore", identity)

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
