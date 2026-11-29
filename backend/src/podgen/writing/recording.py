"""A dialogue recorded turn by turn: model-facing views, the studio clock and the spoken script."""

from copy import deepcopy
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import Field

from podgen.domain.contracts.common import Contract

from .hosts import ShowHosts

VERSION = "conversation-recording/1"
TELLER, LISTENER = "record-teller", "record-listener"
# The planner's bookkeeping of opened and addressed expectations; a teller would announce it aloud.
PLANNER_BOOKKEEPING = ("promises_opened", "promises_addressed")

TELLER_SCHEMA = dict(
    type="object",
    additionalProperties=False,
    required=["paragraphs", "episode_complete"],
    properties=dict(
        paragraphs=dict(
            type="array",
            minItems=1,
            items=dict(
                type="object",
                additionalProperties=False,
                required=["act", "text"],
                properties=dict(act=dict(type=["string", "null"]), text=dict(type="string", minLength=1)),
            ),
        ),
        episode_complete=dict(type="boolean"),
    ),
)
LISTENER_SCHEMA = dict(
    type="object",
    additionalProperties=False,
    required=["speak", "text"],
    properties=dict(speak=dict(type="boolean"), text=dict(type="string")),
)


class RecordingSpec(Contract):
    contract: Literal["conversation-recording/1"] = VERSION
    hosts: ShowHosts
    max_turns: int = Field(default=400, ge=10, le=2000)


def teller_plan(accepted_plan):
    plan = deepcopy(accepted_plan)
    for act in plan.get("plan", {}).get("acts", []):
        for key in PLANNER_BOOKKEEPING:
            act.pop(key, None)
    return plan


def budgets(accepted_plan, words_per_second):
    """Spoken words per act for both hosts: the midpoint of the plan's seconds at the voice pair's rate."""
    rate = Decimal(words_per_second)
    result = {}
    for act in accepted_plan["plan"]["acts"]:
        seconds = act["estimated_seconds_range"]
        middle = Decimal(seconds["min_seconds"] + seconds["max_seconds"]) / 2
        result[act["act_id"]] = int((middle * rate).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    return result


def words(text):
    return len(text.split())


class Conversation:
    """Spoken turns rebuilt deterministically from saved model outputs; queued paragraphs are not spoken."""

    def __init__(self, spec, accepted_plan):
        self.spec = spec
        self.teller = spec.hosts.host("teller")
        self.listener = spec.hosts.host("listener")
        self.budgets = budgets(accepted_plan, spec.hosts.words_per_second)
        self.acts = list(self.budgets)
        self.spoken = []  # dict(speaker, text, act)
        self.queue = []
        self.complete_after_queue = False
        self.act = self.acts[0]
        self.listener_due = False

    def teller_output(self, output):
        unknown = [
            p["act"] for p in output["paragraphs"] if p["act"] is not None and p["act"] not in self.budgets
        ]
        if unknown:
            raise ValueError("recording_unknown_act")
        self.queue = [dict(p) for p in output["paragraphs"]]
        self.complete_after_queue = output["episode_complete"]
        self.release()

    def release(self):
        paragraph = self.queue.pop(0)
        if paragraph["act"] is not None:
            self.act = paragraph["act"]
        self.spoken.append(dict(speaker=self.teller.speaker_id, text=paragraph["text"], act=self.act))
        self.listener_due = not self.finished

    def listener_output(self, output):
        self.listener_due = False
        if output["speak"] and output["text"].strip():
            self.spoken.append(
                dict(speaker=self.listener.speaker_id, text=output["text"].strip(), act=self.act)
            )
            self.queue = []  # the teller continues from her words, not from a prepared paragraph
            self.complete_after_queue = False
            return False
        if self.queue:
            self.release()
            return False
        return True  # the teller needs a new request

    @property
    def finished(self):
        return self.complete_after_queue and not self.queue

    def clock(self):
        spoken = lambda rows: sum(words(row["text"]) for row in rows)  # noqa: E731
        ahead = self.acts[self.acts.index(self.act) + 1 :]
        return dict(
            current_act=self.act,
            act_shares=self.budgets,
            spoken_in_current_act=spoken([row for row in self.spoken if row["act"] == self.act]),
            spoken_in_episode=spoken(self.spoken),
            episode_share=sum(self.budgets.values()),
            acts_ahead=ahead,
        )

    def turns(self):
        return [dict(speaker=row["speaker"], text=row["text"]) for row in self.spoken]

    def script(self):
        utterances = []
        for row in self.spoken:
            if utterances and utterances[-1]["speaker"] == row["speaker"]:
                utterances[-1]["text"] += "\n\n" + row["text"]
            else:
                utterances.append(dict(speaker=row["speaker"], text=row["text"]))
        return dict(utterances=utterances)


def payload(base, spec, conversation, role):
    """The stable role input first; the growing conversation and the clock last."""
    hosts = [host.model_dump(mode="json", exclude={"voice_id"}) for host in spec.hosts.hosts]
    value = dict(base, situation=spec.hosts.situation, hosts=hosts, conversation=conversation.turns())
    if role == TELLER:
        value["clock"] = conversation.clock()
    return value
