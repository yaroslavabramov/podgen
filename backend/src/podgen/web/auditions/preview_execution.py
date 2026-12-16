"""Run only native recording and native short-audio synthesis; no planning or readings."""

import os
import time
from decimal import Decimal
from uuid import uuid5

from podgen.audio.synthesis import speech
from podgen.audio.synthesis.contracts import SynthesisInput
from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.dispatch import bind
from podgen.domain.errors import ContractError
from podgen.episodes.production import providers
from podgen.episodes.production.contracts import ProductionConfig
from podgen.persistence.repository import Repository
from podgen.runtime.evaluation.audio.journal import AudioJournal
from podgen.runtime.evaluation.audio.voice_samples import VoiceSampleConfig, run
from podgen.runtime.evaluation.contracts import RunFailure, WritingRunCommand
from podgen.runtime.evaluation.editorial_inputs import load_editorial_materials
from podgen.runtime.evaluation.invocation.gateway import ModelGateway
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.recording_stage import execute_recording
from podgen.runtime.evaluation.stage import execute_stage

from ..jobs import JobStopped
from . import preview_native


def execute(store, job, model_provider=None, audio_transport=None):
    prepared = job["prepared"]
    version = prepared["version"]
    if version not in preview_native.SUPPORTED:
        raise ContractError("audition_preview_version_changed")
    if digest({k: v for k, v in prepared.items() if k != "manifest_hash"}) != prepared["manifest_hash"]:
        raise ContractError("audition_preview_inputs_changed")
    production = ProductionConfig.model_validate(prepared["production"])
    if production.run_id != job["audition_id"]:
        raise ContractError("audition_preview_inputs_changed")
    generation = Repository(
        store.repo.database, store.repo.objects, store.repo.actor_id, purpose="generation"
    )
    journal = EvaluationJournal(store.repo, store.project)
    if version == preview_native.HOSTED_VERSION:
        manifest = preview_native.materialize(store, journal, generation, production, prepared)
    else:
        manifest = journal.manifest(uuid5(production.run_id, "writing"))
        if manifest["command"] != prepared["command"]:
            raise ContractError("audition_preview_inputs_changed")
    command = WritingRunCommand.model_validate(manifest["command"])
    if (command.project_id, command.actor_id, command.run_id) != (
        store.project,
        store.repo.actor_id,
        uuid5(production.run_id, "writing"),
    ):
        raise ContractError("audition_preview_inputs_changed")
    started = time.monotonic()

    def guard():
        if time.monotonic() - started > command.limits.max_elapsed_seconds:
            raise ContractError("audition_time_limit_exceeded")

    def require_synthesis(kind, identity):
        # Only new writing needs a working speech profile. Previously received
        # responses can still be retrieved and decoded on an offline worker.
        if (
            version == preview_native.HOSTED_VERSION
            and kind in ("model_count", "model_submit")
            and not os.environ.get(production.settings.audio_profile.credential_env)
        ):
            raise JobStopped("audition_audio_not_configured")

    try:
        with journal.lock(command.run_id), bind(require_synthesis):
            journal.execution.prepare(command.run_id)
            materials = load_editorial_materials(
                generation, store.project, command.author_ref, case_id=command.case_id
            )
            scene_ref = journal.record(
                dict(contract="host-preview-scene/1", plan=prepared["scene"], production_ready=False),
                record_id=uuid5(command.run_id, "preview-scene"),
            )
            own_plan = dict(
                accepted_plan=prepared["scene"],
                accepted_plan_ref=scene_ref.model_dump(mode="json"),
                planning_clearance_ref=None,
            )
            from podgen.writing.source_tools import SourceCorpus

            gateway = ModelGateway(
                journal,
                model_provider or providers.model_provider,
                source_corpus=SourceCorpus(materials) if not production.hosts else None,
            )
            common = dict(
                journal=journal,
                gateway=gateway,
                generation=generation,
                command=command,
                manifest=manifest,
                materials=materials,
                totals=dict(input=0, output=0),
                guard=guard,
                own_plan=own_plan,
            )
            store.progress(job, "writing")
            if production.hosts:
                result = execute_recording(**common)
            else:
                result = execute_stage("draft", **common, outputs={}, records={})
            output = result.output
            head = journal.execution.current_head(command.run_id) or {}
            text_cost = head.get("accounting", {}).get("cost_microusd")
        lines = list(speech.spoken_rows(output, prepared.get(speech.KEY)))
        speakers = {u["speaker"] for _, u in lines}
        voices = (
            {h.speaker_id: h.voice_id for h in production.hosts.hosts if h.speaker_id in speakers}
            if production.hosts
            else {}
        )
        source = SynthesisInput(
            output_language=production.output_language,
            speaker_voices=voices,
            utterances=[dict(utterance_id=uuid5(command.run_id, f"utterance:{i}"), **u) for i, u in lines],
        )
        profile = production.settings.audio_profile
        spec = VoiceSampleConfig(profile=profile, source=source, max_cost_usd=profile.reservation_usd)
        audio = AudioJournal(store.repo, store.project, uuid5(job["audition_id"], "preview-audio"))
        store.progress(job, "recording")
        rendered = run(audio, spec, audio_transport or providers.audio_transport())
        if rendered.result_ref is None:
            if version == preview_native.HOSTED_VERSION and rendered.status == "not_configured":
                raise JobStopped("audition_audio_not_configured")
            raise ContractError("audition_audio_" + rendered.status)
        saved = audio.base.read(RuntimeRef.model_validate(rendered.result_ref))
        names = {h.speaker_id: h.display_name for h in production.hosts.hosts} if production.hosts else {}
        return dict(
            kind="preview",
            preview_version=version,
            master=rendered.result_ref,
            script_ref=result.ref.model_dump(mode="json"),
            audio_run_id=str(audio.run_id),
            audio_sha256=saved["blind_audio_blob"]["sha256"],
            utterances=[
                dict(speaker=names.get(u["speaker"], u["speaker"]), text=u["text"])
                for u in output["utterances"]
            ],
            cost=dict(
                text_usd=str(Decimal(text_cost) / 1000000) if text_cost is not None else None,
                audio_usd=str(rendered.committed_usd),
                invoice_verified=False,
            ),
        )
    except RunFailure as error:
        raise ContractError(error.code) from error
