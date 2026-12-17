"""A confirmed repair can reuse an existing take, including its localization."""

import re
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from podgen.domain.errors import Conflict, ContractError
from podgen.runtime.evaluation.audio.journal import record_id
from podgen.runtime.evaluation.audio.local_replacement import localization
from podgen.runtime.evaluation.audio.local_replacement.approval import approve
from podgen.runtime.evaluation.audio.local_replacement.contracts import prefix
from podgen.runtime.evaluation.audio.local_replacement.service import synthesize

VERSION = "repair-delivery/1"


@dataclass(frozen=True)
class RepairAttempt:
    """The native proposal and receipt bound to an exact provider submission."""

    target: str
    receipt_id: UUID
    number: int
    retry_id: str

    @classmethod
    def resolve(cls, run, action, identity):
        from .recognition import verified_render_id

        render = verified_render_id(run)
        token, _, key = identity.partition(":")
        match = re.fullmatch(r"(local-replacement:([^:]+)(:localization:[0-9a-f]{64})?):attempt:([12])", key)
        if not match or token != str(render):
            raise Conflict("episode_repair_master_binding_mismatch")
        root, target, localization, number = match.groups()
        if action != ("audio_localization" if localization else "audio_replacement"):
            raise Conflict("episode_repair_master_binding_mismatch")
        return cls(target, record_id(render, key + ":receipt"), int(number), f"{render}:{root}:attempt:2")


def permits(run, action, identity, delivery):
    if not delivery or delivery.get("version") != VERSION:
        return False
    try:
        attempt = RepairAttempt.resolve(run, action, identity)
    except Conflict:
        return False
    targets = delivery["targets"]
    return attempt.target in targets and (attempt.number == 1 or targets[attempt.target] == action)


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
    # separate explicit confirmation and a rejected first receipt in the journal.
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
        audio,
        proposal_id,
        synthesis,
        retry_reason=reason if retry == "audio_replacement" else None,
        selection=sorted(delivery["targets"]) if delivery else None,
    )
    if status != "synthesized":
        raise ContractError("episode_repair_" + status)
    status = localization.run(
        audio, proposal_id, recognition, retry_reason=reason if retry == "audio_localization" else None
    )
    if status != "extraction_ready":
        raise ContractError("episode_repair_" + status)
