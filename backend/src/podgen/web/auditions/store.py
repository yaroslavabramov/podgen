"""Durable audition admission, queue transitions and bounded owner-scoped reads."""

from podgen.domain.errors import AccessDenied, Conflict
from podgen.persistence.database import json_text, one, query


class Auditions:
    def __init__(self, web_store, executor):
        self.web = web_store
        self.repo, self.project = web_store.repo, web_store.project
        self.executor = executor

    def by_fingerprint(self, fingerprint):
        with self.repo.database.read_transaction() as tx:
            self.web.authorize(tx)
            row = one(
                tx,
                "SELECT * FROM web_auditions WHERE project_id=:p AND actor_id=:a AND fingerprint=:f",
                p=self.project,
                a=self.repo.actor_id,
                f=fingerprint,
            )
            return dict(row) if row else None

    def get(self, identity):
        with self.repo.database.read_transaction() as tx:
            self.web.authorize(tx)
            row = one(
                tx,
                "SELECT * FROM web_auditions WHERE project_id=:p AND actor_id=:a AND audition_id=:id",
                p=self.project,
                a=self.repo.actor_id,
                id=identity,
            )
            if row is None:
                raise AccessDenied()
            return dict(row)

    def insert(self, identity, fingerprint, settings_hash, request, prepared):
        with self.repo.database.transaction() as tx:
            self.web.authorize(tx, write=True)
            query(
                tx,
                """INSERT INTO web_auditions(project_id,actor_id,audition_id,fingerprint,settings_hash,request,prepared)
              VALUES(:p,:a,:id,:f,:s,CAST(:r AS jsonb),CAST(:b AS jsonb)) ON CONFLICT DO NOTHING""",
                p=self.project,
                a=self.repo.actor_id,
                id=identity,
                f=fingerprint,
                s=settings_hash,
                r=json_text(request),
                b=json_text(prepared),
            )
        return self.get(identity)

    def list(self, before=None):
        with self.repo.database.read_transaction() as tx:
            self.web.authorize(tx)
            return [
                dict(r)
                for r in query(
                    tx,
                    """SELECT * FROM web_auditions WHERE project_id=:p AND actor_id=:a
                    AND request->>'kind' IS DISTINCT FROM 'voice'
                    AND (CAST(:b AS uuid) IS NULL OR (created_at,audition_id) <
                      (SELECT created_at,audition_id FROM web_auditions WHERE project_id=:p AND actor_id=:a AND audition_id=:b))
                    ORDER BY created_at DESC,audition_id DESC LIMIT 21""",
                    p=self.project,
                    a=self.repo.actor_id,
                    b=before,
                ).mappings()
            ]

    def enqueue(self, identity, confirmation, paid):
        with self.repo.database.transaction() as tx:
            self.web.authorize(tx, write=True)
            row = one(
                tx,
                "SELECT * FROM web_auditions WHERE project_id=:p AND actor_id=:a AND audition_id=:id FOR UPDATE",
                p=self.project,
                a=self.repo.actor_id,
                id=identity,
            )
            if row is None:
                raise AccessDenied()
            if confirmation != row["prepared"]["manifest_hash"]:
                raise Conflict("audition_quote_changed")
            if row["status"] in ("completed", "queued", "running"):
                return dict(row)
            if not paid:
                raise Conflict("paid_previews_disabled")
            if row["status"] not in ("prepared", "interrupted"):
                raise Conflict("audition_failed_requires_inspection")
            query(
                tx,
                "UPDATE web_auditions SET status='queued',error_code=NULL,updated_at=now() WHERE project_id=:p AND audition_id=:id",
                p=self.project,
                id=identity,
            )
        return self.get(identity)

    def recover(self, tx):
        query(
            tx,
            "UPDATE web_auditions SET status='interrupted',error_code='worker_interrupted',updated_at=now() WHERE project_id=:p AND actor_id=:a AND status='running'",
            p=self.project,
            a=self.repo.actor_id,
        )

    def claim(self):
        with self.repo.database.transaction() as tx:
            self.web.authorize(tx, write=True)
            row = one(
                tx,
                """UPDATE web_auditions SET status='running',updated_at=now() WHERE (project_id,audition_id) IN
             (SELECT project_id,audition_id FROM web_auditions WHERE project_id=:p AND actor_id=:a AND status='queued' ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *""",
                p=self.project,
                a=self.repo.actor_id,
            )
            return dict(row) if row else None

    def finish(self, job, status, code=None, result=None):
        with self.repo.database.transaction() as tx:
            if status == "completed":
                self.web.authorize(tx, write=True)
            query(
                tx,
                "UPDATE web_auditions SET status=:s,error_code=:e,result=CAST(:r AS jsonb),updated_at=now() WHERE project_id=:p AND audition_id=:id AND status='running'",
                p=self.project,
                id=job["audition_id"],
                s=status,
                e=code,
                r=json_text(result),
            )

    def execute(self, job):
        self.executor(self, job)


def public(row):
    result = row["result"] or {}
    return dict(
        id=str(row["audition_id"]),
        status=row["status"],
        settings_hash=row["settings_hash"],
        settings=row["request"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        confirmation=row["prepared"]["manifest_hash"],
        max_cost_usd=row["prepared"]["max_cost_usd"],
        error_code=row["error_code"],
        utterances=result.get("utterances"),
        cost=result.get("cost"),
        has_audio=bool(result.get("master")),
    )
