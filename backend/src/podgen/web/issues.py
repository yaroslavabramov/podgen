"""The browser sees stable recovery choices, not arbitrary diagnostics from archived runs."""

from enum import StrEnum, auto


class Issue(StrEnum):
    RUN_COST_BUDGET_EXCEEDED = auto()
    EPISODE_RESEARCH_JOB_ALLOWANCE_EXHAUSTED = auto()
    EPISODE_WRITING_BUDGET_EXHAUSTED = auto()
    EPISODE_REVISION_ALLOWANCE_EXHAUSTED = auto()
    EPISODE_SHORT_SCRIPT_CONFIRMATION_REQUIRED = auto()
    EPISODE_FINAL_LOCAL_REPAIR_EXHAUSTED = auto()
    EPISODE_FINAL_LOCAL_REPAIR_REQUIRES_MATERIAL = auto()
    INDEPENDENT_REVIEW_REVISION_LIMIT_EXHAUSTED = auto()
    EPISODE_AUDIO_REPAIR_EXHAUSTED = auto()
    EPISODE_AUDIO_VERIFICATION_PROVIDER_REJECTED = auto()
    EPISODE_AUDIO_VERIFICATION_RETRY_EXHAUSTED = auto()
    EPISODE_AUDIO_VERIFICATION_BUDGET_EXHAUSTED = auto()
    EPISODE_RESEARCH_PROVIDER_REJECTED = auto()
    EPISODE_RESEARCH_INVALID_POLL_RESPONSE = auto()
    EPISODE_REPAIR_PROVIDER_REJECTED = auto()
    EPISODE_REPAIR_ASR_PROVIDER_REJECTED = auto()
    EPISODE_CHANGED_RELOAD_BEFORE_ACTION = auto()
    EPISODE_WRITING_BUDGET_STOP_CHANGED = auto()
    AUDITION_PREVIEW_INPUTS_CHANGED = auto()
    AUDITION_TIME_LIMIT_EXCEEDED = auto()
    JOB_GRANT_REVOKED = auto()
    JOB_DISPATCH_STOPPED = auto()
    WORKER_INTERRUPTED = auto()
    NEW_SPENDING_PAUSED = auto()
    PROVIDER_ALLOWANCE_EXCEEDED = auto()
    PROVIDER_UNAVAILABLE = auto()
    PROVIDER_REJECTED = auto()
    PROVIDER_OUTCOME_UNKNOWN = auto()
    NEEDS_ATTENTION = auto()

    @classmethod
    def _missing_(cls, value):
        if isinstance(value, str):
            if value == "audition_audio_not_configured" or value.endswith("_credential_missing"):
                return cls.PROVIDER_UNAVAILABLE
            if value.endswith(("_outcome_unknown", "_charge_unresolved")):
                return cls.PROVIDER_OUTCOME_UNKNOWN
            if value.endswith("_provider_rejected"):
                return cls.PROVIDER_REJECTED
        return cls.NEEDS_ATTENTION
