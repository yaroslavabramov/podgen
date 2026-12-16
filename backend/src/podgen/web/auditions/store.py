"""Durable audition admission, queue transitions and bounded owner-scoped reads."""

from podgen.domain.canonical import digest
from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.persistence.database import json_text, one, query

from ..funding import preview_purchase
from ..identity import audit
from ..jobs import AUDITIONS, transitions
from .preview_native import SUPPORTED


class Auditions:
    def __init__(self, web_store, *, offers=None):
        self.web = web_store
        self.repo, self.project = web_store.repo, web_store.project
        self.offers = offers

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
            return self._row(tx, identity, lock=False)

    def insert(
        self, identity, fingerprint, settings_hash, request, prepared, *, validate=None, context_id=None
    ):
        with self.repo.database.transaction() as tx:
            self.web.authorize(tx, write=True)
            if validate is not None:
                validate(tx)
            inserted = one(
                tx,
                """INSERT INTO web_auditions(project_id,actor_id,audition_id,fingerprint,settings_hash,request,prepared,prepared_by)
              VALUES(:p,:a,:id,:f,:s,CAST(:r AS jsonb),CAST(:b AS jsonb),:by) ON CONFLICT DO NOTHING RETURNING *""",
                p=self.project,
                a=self.repo.actor_id,
                id=identity,
                f=fingerprint,
                s=settings_hash,
                r=json_text(request),
                b=json_text(prepared),
                by=self.web.initiator_id,
            )
            # A competing insert may have committed while this statement was waiting.
            row = dict(inserted) if inserted else self._row(tx, identity, lock=False)
            if context_id is not None:
                self._attach(tx, context_id, identity)
            return row

    def attach(self, context_id, identity):
        """Membership belongs to a draft/show; paid content keeps its existing identity."""
        with self.repo.database.transaction() as tx:
            self.web.authorize(tx, write=True)
            self._attach(tx, context_id, identity)

    def _attach(self, tx, context_id, identity):
        row = one(
            tx,
            """INSERT INTO web_audition_contexts(project_id,actor_id,context_id,audition_id,created_at)
            SELECT project_id,actor_id,:c,audition_id,created_at FROM web_auditions
            WHERE project_id=:p AND actor_id=:a AND audition_id=:id
            ON CONFLICT DO NOTHING RETURNING audition_id""",
            p=self.project,
            a=self.repo.actor_id,
            c=context_id,
            id=identity,
        )
        if row is None:
            # A duplicate is fine; an inaccessible audition is not.
            exists = one(
                tx,
                """SELECT audition_id FROM web_audition_contexts
                WHERE project_id=:p AND actor_id=:a AND context_id=:c AND audition_id=:id""",
                p=self.project,
                a=self.repo.actor_id,
                c=context_id,
                id=identity,
            )
            if exists is None:
                raise AccessDenied()

    def list(self, before=None, *, context_id=None):
        with self.repo.database.read_transaction() as tx:
            self.web.authorize(tx)
            source = (
                "web_auditions a"
                if context_id is None
                else """
                web_audition_contexts c JOIN LATERAL (
                  SELECT * FROM web_auditions
                  WHERE project_id=c.project_id AND audition_id=c.audition_id
                  LIMIT 1
                ) a ON true"""
            )
            membership = (
                "" if context_id is None else "AND c.project_id=:p AND c.actor_id=:a AND c.context_id=:c"
            )
            ordered = "a" if context_id is None else "c"
            return [
                dict(r)
                for r in query(
                    tx,
                    f"""SELECT a.* FROM {source}
                    WHERE a.project_id=:p AND a.actor_id=:a {membership}
                    AND a.request->>'kind' IS DISTINCT FROM 'voice'
                    AND (CAST(:b AS uuid) IS NULL OR ({ordered}.created_at,{ordered}.audition_id) <
                      (SELECT created_at,audition_id FROM web_auditions
                       WHERE project_id=:p AND actor_id=:a AND audition_id=:b))
                    ORDER BY {ordered}.created_at DESC,{ordered}.audition_id DESC LIMIT 21""",
                    p=self.project,
                    a=self.repo.actor_id,
                    b=before,
                    c=context_id,
                ).mappings()
            ]

    def _row(self, tx, identity, *, lock):
        row = one(
            tx,
            "SELECT * FROM web_auditions WHERE project_id=:p AND actor_id=:a AND audition_id=:id"
            + (" FOR UPDATE" if lock else ""),
            p=self.project,
            a=self.repo.actor_id,
            id=identity,
        )
        if row is None:
            raise AccessDenied()
        return dict(row)

    def _replay(self, tx, row, approval, quote_hash=None):
        """Exact retries keep the original price even if that offer has since retired."""
        if approval != confirmation(row):
            raise Conflict("audition_quote_changed")
        if row["status"] in ("prepared", "interrupted", "cancelled"):
            return None
        if row["status"] not in ("completed", "queued", "running"):
            raise Conflict("audition_failed_requires_inspection")
        if not self.web.hosted:
            return row
        return self.web.funding.replay(
            tx,
            row,
            initiator_id=self.web.initiator_id,
            grant_revision=self.web.grant_revision,
            request_hash=_request_hash(row, approval),
            quote_hash=quote_hash,
        )

    def _purchase(self, row, approval):
        if self.web.hosted:
            if row["prepared"].get("version") not in SUPPORTED:
                raise ContractError("unsupported_paid_preview")
            if self.offers is None:
                raise ContractError("workspace_presets_unavailable")
            self.offers.preset(row["request"]["preset_id"], row["request"]["preset_hash"])
            if not self.offers.enable_paid_previews:
                raise Conflict("paid_previews_disabled")
            return preview_purchase(
                row,
                initiator_id=self.web.initiator_id,
                grant_revision=self.web.grant_revision,
                request_hash=_request_hash(row, approval),
            )

    def quote(self, identity, confirmation):
        if not self.web.hosted:
            raise AccessDenied()
        with self.repo.database.read_transaction() as tx:
            self.web.authorize(tx, spend=True)
            row = self._row(tx, identity, lock=False)
            saved = self._replay(tx, row, confirmation)
            if saved is not None:
                return saved
            return self.web.funding.quote(tx, self._purchase(row, confirmation))

    def enqueue(self, identity, confirmation, paid, *, quote_hash=None, available):
        with self.repo.database.transaction() as tx:
            self.web.authorize(tx, write=True, spend=True)
            row = self._row(tx, identity, lock=True)
            if self._replay(tx, row, confirmation, quote_hash) is not None:
                return row
            if not paid:
                raise Conflict("paid_previews_disabled")
            purchase = self._purchase(row, confirmation)
            if not available(tx):
                raise Conflict("worker_unavailable")
            admission = self.web.funding.reserve(tx, purchase, quote_hash) if purchase else None
            queued = one(
                tx,
                """UPDATE web_auditions SET status='queued',error_code=NULL,result=NULL,
                    updated_at=now(),available_at=clock_timestamp(),initiator_id=:initiator,
                    grant_revision=:revision,admission_id=:admission
                    WHERE project_id=:p AND audition_id=:id RETURNING *""",
                p=self.project,
                id=identity,
                initiator=self.web.initiator_id,
                revision=self.web.grant_revision,
                admission=admission,
            )
            audit.record(tx, self.web, "preview", identity)
            return dict(queued)

    def cancel(self, identity, *, expected_confirmation=None):
        with self.repo.database.transaction() as tx:
            self.web.authorize(tx, write=True)
            row = self._row(tx, identity, lock=True)
            if row["status"] == "cancelled":
                return row
            if self.web.hosted and confirmation(row) != expected_confirmation:
                raise Conflict("audition_quote_changed")
            cancelled = transitions.finish(tx, AUDITIONS.job(row), self.web.funding, "cancelled")
            audit.record(tx, self.web, "cancel_preview", identity)
            return cancelled


def _request_hash(row, approval):
    return digest(dict(audition_id=str(row["audition_id"]), confirmation=approval))


def confirmation(row):
    manifest = row["prepared"]["manifest_hash"]
    version = row["confirmation_version"]
    return digest(dict(manifest=manifest, version=version)) if version else manifest


def public(row):
    result = row["result"] or {}
    return dict(
        id=str(row["audition_id"]),
        status=row["status"],
        phase=result.get("phase"),
        settings_hash=row["settings_hash"],
        settings=row["request"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        confirmation=confirmation(row),
        max_cost_usd=row["prepared"]["max_cost_usd"],
        error_code=row["error_code"],
        utterances=result.get("utterances"),
        cost=result.get("cost"),
        has_audio=bool(result.get("master")),
    )
