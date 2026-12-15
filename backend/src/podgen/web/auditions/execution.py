"""Native recording, independent readings and native audio; never a second generator."""

from decimal import Decimal
from types import SimpleNamespace

from podgen.audio.synthesis import speech
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import Conflict, ContractError
from podgen.episodes.production import audio as production_audio
from podgen.episodes.production import providers
from podgen.episodes.production.contracts import ProductionConfig
from podgen.runtime.evaluation.contracts import RunFailure, WritingRunCommand
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.runtime.evaluation.service import WritingEvaluation


def execute(store, job, *, paid, model_provider=None, audio_transport=None):
    from podgen.runtime.dispatch import bind

    with bind(lambda *_: store.get(job["audition_id"])):
        return _execute(store, job, paid=paid, model_provider=model_provider, audio_transport=audio_transport)


def _execute(store, job, *, paid, model_provider=None, audio_transport=None):
    if not paid:
        raise ContractError("paid_previews_disabled")
    # Reauthorize the saved owner at execution time, not from the enqueue snapshot.
    row = store.get(job["audition_id"])
    if row["status"] == "completed":
        return
    if row["status"] != "running":
        raise Conflict("audition_not_claimed")
    if row["prepared"].get("kind") == "voice":
        from .voice import execute as execute_voice

        return execute_voice(store, row, audio_transport)
    if row["prepared"].get("version") == "host-recording-preview/2":
        from .preview_execution import execute as preview_execute

        return preview_execute(store, row, model_provider, audio_transport)
    prepared = row["prepared"]
    config = ProductionConfig.model_validate(prepared["production"])
    command = WritingRunCommand.model_validate(prepared["command"])
    writer = WritingEvaluation(store.repo, model_provider or providers.model_provider)
    try:
        result = writer.run(command)
        if result.get("review_status") != "keep":
            raise ContractError("audition_reading_requires_changes")
        journal = EvaluationJournal(store.repo, store.project)
        output = journal.read(RuntimeRef.model_validate(result["outcome_ref"]))["output"]
        audio, assembly, ref, _ = production_audio.render(
            SimpleNamespace(repo=store.repo, project=store.project),
            config,
            dict(
                writing_run_id=str(command.run_id),
                outcome_ref=result["outcome_ref"],
                speech_projection=prepared.get(speech.KEY),
            ),
            audio_transport or providers.audio_transport(),
        )
        saved = audio.base.read(RuntimeRef.model_validate(ref))
        from podgen.runtime.evaluation.audio.accounting import OperationLedger

        manifest = audio.get("manifest")
        ledger = OperationLedger(audio, manifest)
        _, audio_cost = ledger.totals(audio, manifest)
        head = journal.execution.current_head(command.run_id) or {}
        text_cost = head.get("accounting", {}).get("cost_microusd")
        names = {h.speaker_id: h.display_name for h in config.hosts.hosts} if config.hosts else {}
        value = dict(
            master=ref,
            audio_run_id=str(audio.run_id),
            utterances=[
                dict(speaker=names.get(u["speaker"], u["speaker"]), text=u["text"])
                for u in output["utterances"]
            ],
            cost=dict(
                text_usd=str(Decimal(text_cost) / 1000000) if text_cost is not None else None,
                audio_usd=str(audio_cost),
                invoice_verified=False,
            ),
            audio_sha256=saved["master_pcm_blob"]["sha256"],
        )
        store.finish(job, "completed", result=value)
    except RunFailure as error:
        raise ContractError(error.code) from error
