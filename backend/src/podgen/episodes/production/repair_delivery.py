"""A confirmed repair can reuse an existing take, including its localization."""

from decimal import Decimal

from podgen.domain.errors import ContractError
from podgen.runtime.evaluation.audio.local_replacement import localization
from podgen.runtime.evaluation.audio.local_replacement.approval import approve
from podgen.runtime.evaluation.audio.local_replacement.contracts import prefix
from podgen.runtime.evaluation.audio.local_replacement.service import synthesize

VERSION = "repair-delivery/1"


def _budget(reservation, limit):
    return dict(
        reservation_per_request_usd=reservation,
        max_cost_usd=str(Decimal(reservation) * limit),
        max_requests=limit,
    )


def deliver(audio, proposal_id, proposal, settings, synthesis, recognition, reason, delivery):
    if delivery is not None and delivery.get("version") != VERSION:
        raise ContractError("unknown_repair_delivery_policy")
    # This is a lifetime ceiling. A second dispatch still needs both a
    # separate funded confirmation and a rejected first receipt in the journal.
    limit = 2 if delivery is not None else 1
    retry = delivery["targets"][str(proposal_id)] if delivery is not None else None
    if audio.get(prefix(proposal_id) + ":approval") is None:
        approve(
            audio,
            proposal_id,
            dict(
                proposal_hash=proposal["proposal_hash"],
                reason=reason,
                **_budget(settings.audio_profile.reservation_usd, limit),
                localization_budget=_budget(settings.audio_verification.reservation_usd, limit),
            ),
        )
    status = synthesize(
        audio, proposal_id, synthesis, retry_reason=reason if retry == "audio_replacement" else None
    )
    if status != "synthesized":
        raise ContractError("episode_repair_" + status)
    status = localization.run(
        audio, proposal_id, recognition, retry_reason=reason if retry == "audio_localization" else None
    )
    if status != "extraction_ready":
        raise ContractError("episode_repair_" + status)
