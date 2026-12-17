"""Master and retake recognition share the pinned budget of their production render."""

from dataclasses import dataclass
from itertools import batched
from uuid import uuid5

from podgen.audio.http import RawAudioTransport
from podgen.domain.errors import ContractError
from podgen.runtime.recording.fidelity.contracts import FidelityConfigV3, prefix
from podgen.runtime.recording.fidelity.service import run as recognize
from podgen.runtime.recording.fidelity.service import run_with_report, state
from podgen.runtime.recording.journal import AudioJournal

from .contracts import ProductionConfig

REJECTED = "episode_audio_verification_provider_rejected"
TERMINAL = frozenset(
    {
        "episode_audio_verification_retry_exhausted",
        "episode_audio_verification_budget_exhausted",
        "episode_audio_verification_outcome_unknown",
    }
)


def verified_render_id(run_id):
    return uuid5(run_id, "audio-render/2")


def render_id(config):
    if config.settings.audio_verification:
        return verified_render_id(config.run_id)
    return uuid5(config.run_id, "audio-render/1")


def _retry_policy(settings, reason):
    return dict(reason=reason, max_total_cost_usd=settings.max_cost_usd)


@dataclass
class Retry:
    """One explicit grant for the already refused master or retake reached during resume."""

    reason: str
    used: bool = False

    def policy(self, settings):
        if self.used:
            return None
        self.used = True
        return _retry_policy(settings, self.reason)


def audit_config(audio, config, settings, subject, name):
    return FidelityConfigV3(
        audit_id=uuid5(config.run_id, name),
        comparison_run_id=audio.run_id,
        recognition=settings.recognition,
        credential_env=settings.credential_env,
        price=settings.price,
        max_cost_usd=settings.max_cost_usd,
        subject=subject,
        reservation_usd=settings.max_cost_usd,
        delivery_budget_ref=audio.ref("manifest"),
    )


def verify(audio, config, settings, subject, name, transport, *, retry=None):
    audit = audit_config(audio, config, settings, subject, name)
    status, report = run_with_report(
        audio,
        audit,
        transport or RawAudioTransport(timeout_seconds=settings.recognition.request_timeout_seconds),
        retry_if_rejected=(lambda: retry.policy(settings)) if retry else None,
    )
    if status != "candidates_generated":
        raise ContractError("episode_audio_verification_" + status)
    return audit.audit_id, report


def retry_recognition(repo, project, row, reason):
    """Authorize one more delivery after a complete provider rejection."""
    from .providers import recognition_transport

    config = ProductionConfig.model_validate(row["configuration"])
    settings = config.settings.audio_verification
    if settings is None or row["progress"].get("error_code") != REJECTED:
        raise ContractError("episode_recognition_retry_requires_provider_rejection")
    audio = AudioJournal(repo, project, verified_render_id(config.run_id))
    names = [f"audio-verification/1:{i}" for i in range(settings.max_repair_rounds + 1)]
    names += [f"{name}:part:{p}" for name in names[1:] for p in range(len(audio.get("manifest")["cells"]))]
    for batch in batched(names, 64):
        keys = [prefix(uuid5(config.run_id, name)) + ":manifest" for name in batch]
        for name, manifest in zip(batch, audio.get_many(keys), strict=True):
            if manifest is None:
                continue
            subject = dict(kind=manifest["subject_kind"], ref=manifest["subject_ref"])
            audit = audit_config(audio, config, settings, subject, name)
            if state(audio, audit) != "provider_rejected":
                continue
            policy = _retry_policy(settings, reason)
            return recognize(audio, audit, recognition_transport(config.settings), retry_policy=policy)
    raise ContractError("episode_recognition_retry_found_no_rejected_recognition")
