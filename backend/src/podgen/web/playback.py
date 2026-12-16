"""Resolve the user's published version before starting any private object request."""

from uuid import UUID

from podgen.domain.contracts.common import BlobRef, RuntimeRef
from podgen.domain.errors import AccessDenied, Conflict
from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.database import json_text, one
from podgen.persistence.read_authorization import read_connection, read_operation
from podgen.persistence.runtime_graph import RuntimeGraph
from podgen.runtime.evaluation.audio.assembly.subject import resolve
from podgen.runtime.evaluation.audio.journal import AudioJournal

from . import content
from .media_access import AudioSource, current_revision
from .media_http import prepare, serve


def episode(request, store, identity, revision, download):
    repo, project = store.repo, store.project

    def check(tx):
        store.authorize(tx)
        current_revision(tx, repo, project, identity, revision)

    graph = RuntimeGraph()
    with graph.bind(repo), read_operation(repo):
        with read_connection(repo) as tx:
            store.authorize(tx)
            row = ProductionJournal(repo, project, identity).read(tx=tx)
        if row["revision"] != revision:
            raise Conflict("episode_master_changed_reload_before_playback")
        _, binding, subject = content.master(repo, project, row)
        blob = BlobRef.model_validate(subject["audio_blob"])

        source = AudioSource(repo, project, binding.ref, blob, check, graph)
        deliver = prepare(request, source, filename=f"podgen-{identity}.wav" if download else None)
    return deliver()


def sample(request, store, samples, profile, identity):
    if samples.web is not store:
        raise AccessDenied()
    return serve(request, samples.source(profile, identity))


def audition(request, store, auditions, identity):
    if auditions.web is not store:
        raise AccessDenied()
    row = auditions.get(identity)
    if row["status"] != "completed" or not row["result"]:
        raise Conflict("audition_not_completed")
    result = row["result"]
    repo, project = store.repo, store.project
    journal = AudioJournal(repo, project, UUID(result["audio_run_id"]))
    ref = RuntimeRef.model_validate(result["master"])

    def check(tx):
        store.authorize(tx)
        if not one(
            tx,
            """SELECT 1 FROM web_auditions WHERE project_id=:p AND actor_id=:actor AND audition_id=:id
                AND status='completed' AND result->>'audio_sha256'=:sha
                AND result->'master'=CAST(:master AS jsonb) AND result->>'audio_run_id'=:run""",
            p=project,
            actor=repo.actor_id,
            id=identity,
            sha=result["audio_sha256"],
            run=result["audio_run_id"],
            master=json_text(ref),
        ):
            raise AccessDenied()

    graph = RuntimeGraph()
    with graph.bind(repo), read_operation(repo):
        if result.get("kind") in ("voice", "preview"):
            saved = journal.base.read(ref)
            if saved.get("contract") != "audio-sample-result/1":
                raise Conflict("audition_audio_binding_changed")
            blob = BlobRef.model_validate(saved["blind_audio_blob"])
        else:
            blob = BlobRef.model_validate(resolve(journal, ref)["audio_blob"])
        if blob.sha256 != result["audio_sha256"]:
            raise Conflict("audition_audio_binding_changed")

        deliver = prepare(request, AudioSource(repo, project, ref, blob, check, graph))
    return deliver()
