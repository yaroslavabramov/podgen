"""Bounded project-scoped UI queries and optimistic writes; no provider calls here."""

from uuid import uuid4

from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.persistence.access_facts import access_facts
from podgen.persistence.database import json_text, one, query, read_only

from . import library
from .command_admission import Action, admit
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

    def authorize(self, tx, *, write=False, spend=False, manage=False, episode_id=None):
        if self.repo.purpose != "evaluation":
            raise AccessDenied()
        if self.hosted:
            row = access.authorize(
                tx, self.grant, write=write, spend=spend, manage=manage, episode_id=episode_id
            )
        else:
            row = access.local_executor(
                tx,
                self.project,
                self.repo.actor_id,
                lock=(write or spend) and not read_only(tx),
                episode_id=episode_id,
            )
            if manage or not row:
                raise AccessDenied()
        # The membership join already returned the internal actor's role. The
        # browser grant itself must still be checked at each delivery boundary.
        facts = access_facts(self.repo, tx, owned_read_only=True)
        if facts is not None:
            facts.roles[self.project] = dict(role=row["executor_role"])
        return row.get("episode_revision")

    def authorize_episode(self, tx, identity, revision):
        current = self.authorize(tx, episode_id=identity)
        if current is None:
            raise AccessDenied()
        if current != revision:
            raise Conflict("episode_master_changed_reload_before_playback")

    def validate_installation(self):
        if self.hosted:
            raise AccessDenied()
        self.check_access()

    def check_access(self, *, write=False, spend=False):
        with self.repo.database.read_transaction() as tx:
            self.authorize(tx, write=write, spend=spend)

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

    def save_show(self, value, identity=None, expected=None, *, validate=None):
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
                    if not one(
                        tx,
                        "SELECT 1 FROM web_shows WHERE project_id=:p AND show_id=:s AND actor_id=:a",
                        **params,
                    ):
                        raise AccessDenied()
                    raise Conflict("show_changed_reload_before_saving")
                revision = changed["revision"]
            if validate is not None:
                # Only a fresh revision needs a live catalogue check. A failure
                # rolls back the new head in this same transaction.
                validate(tx)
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

    def enqueue(self, command_id, run_id, operation, payload, *, admission=None):
        return admit(self, Action(command_id, run_id, operation, payload), admission)
