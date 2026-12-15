"""A dialogue recorded turn by turn: speakers' role views, the studio clock and the spoken script.

Each agent sees its own earlier words as its own (assistant) turns and the other host's words as the
incoming side of the conversation, and answers in plain speech. Stable data comes first and the clock
last, so the cached prefix grows with the conversation.
"""

import json
import re
from copy import deepcopy
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import Field

from podgen.domain.contracts.common import Contract

from .hosts import ShowHosts
from .recording_opening import OPENING_ROLE

VERSION = "conversation-recording/1"
TELLER, LISTENER = "record-teller", "record-listener"
END, SILENT = "[END]", "[SILENT]"
OPENING = "[The recording starts. Your co-host sits across the table.]"
SILENCE_NOTE = "[Your co-host stays silent and listens.]"
BREAKPOINT = {"mode": "explicit"}
# The planner's bookkeeping of opened and addressed expectations; a teller would announce it aloud.
PLANNER_BOOKKEEPING = ("promises_opened", "promises_addressed")
LABEL = re.compile(r"^\[([^\]\s]+)\]$")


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


def parse_teller(text, acts):
    """Paragraphs separated by blank lines; `[A3]` on its own line starts an act; `[END]` closes the episode."""
    paragraphs, act, complete = [], None, False
    for block in (b.strip() for b in re.split(r"\n\s*\n", text.strip())):
        ended = complete
        lines = block.splitlines()
        while lines and LABEL.match(lines[0].strip()):
            label = LABEL.match(lines[0].strip()).group(1)
            if "[" + label + "]" == END:
                complete = True
            elif label in acts:
                act = label
            else:
                raise ValueError("recording_unknown_act")
            lines = lines[1:]
        body = "\n".join(lines).strip()
        if body.endswith(END):
            complete, body = True, body[: -len(END)].strip()
        if not body:
            continue
        if ended:
            raise ValueError("recording_speech_after_end")
        paragraphs.append(dict(act=act, text=body))
        act = None
    if not paragraphs:
        raise ValueError("recording_teller_said_nothing")
    return dict(paragraphs=paragraphs, episode_complete=complete)


def parse_listener(text):
    value = text.strip()
    if value == SILENT:
        return dict(speak=False, text="")
    if SILENT in value or not value:
        raise ValueError("recording_listener_marker_mixed_with_speech")
    return dict(speak=True, text=value)


class Conversation:
    """Turns rebuilt deterministically from saved outputs; queued paragraphs are not spoken."""

    def __init__(self, spec, accepted_plan, *, single_opening_turn=False, shared_opening=False):
        self.shared_opening = shared_opening
        self.opening_rows = 0
        self.single_opening_turn = single_opening_turn
        self.spec = spec
        self.teller = spec.hosts.host("teller")
        self.listener = spec.hosts.host("listener")
        self.budgets = budgets(accepted_plan, spec.hosts.words_per_second)
        self.acts = list(self.budgets)
        self.rows = []  # dict(speaker, text|None for silence, act, starts)
        self.queue = []
        self.complete_after_queue = False
        self.act = self.acts[0]
        self.listener_due = False

    @property
    def first_role(self):
        return OPENING_ROLE if self.shared_opening else TELLER

    def opening_output(self, utterances):
        for row in utterances:
            self.rows.append(dict(speaker=row["speaker"], text=row["text"], act=self.act, starts=None))
        self.opening_rows = len(self.rows)

    def teller_output(self, output):
        self.queue = [dict(p) for p in output["paragraphs"]]
        self.complete_after_queue = output["episode_complete"]
        if self.single_opening_turn and not self.rows and len(self.queue) > 1:
            # Only the first turn is on air. Extra preparation stays in the archived response.
            self.queue = self.queue[:1]
            self.complete_after_queue = False
        self.release()

    def release(self):
        paragraph = self.queue.pop(0)
        if paragraph["act"] is not None:
            self.act = paragraph["act"]
        self.rows.append(
            dict(
                speaker=self.teller.speaker_id, text=paragraph["text"], act=self.act, starts=paragraph["act"]
            )
        )
        self.listener_due = not self.finished

    def listener_output(self, output):
        """Return True when the teller must be asked again."""
        self.listener_due = False
        if output["speak"]:
            self.rows.append(
                dict(speaker=self.listener.speaker_id, text=output["text"], act=self.act, starts=None)
            )
            self.queue, self.complete_after_queue = [], False  # the teller continues from her words
            return True
        self.rows.append(dict(speaker=self.listener.speaker_id, text=None, act=self.act, starts=None))
        if self.queue:
            self.release()
            return False
        return True

    @property
    def finished(self):
        return self.complete_after_queue and not self.queue

    def spoken(self):
        return [row for row in self.rows if row["text"] is not None]

    def clock(self):
        def said(rows):
            return sum(words(row["text"]) for row in rows)

        spoken = self.spoken()
        ahead = self.acts[self.acts.index(self.act) + 1 :]
        return dict(
            current_act=self.act,
            act_shares=self.budgets,
            spoken_in_current_act=said([row for row in spoken if row["act"] == self.act]),
            spoken_in_episode=said(spoken),
            episode_share=sum(self.budgets.values()),
            acts_ahead=ahead,
        )

    def script(self):
        utterances = []
        for row in self.spoken():
            if utterances and utterances[-1]["speaker"] == row["speaker"]:
                utterances[-1]["text"] += "\n\n" + row["text"]
            else:
                utterances.append(dict(speaker=row["speaker"], text=row["text"]))
        return dict(utterances=utterances)

    def messages(self, role, data, *, opening_direction=None, listener_opening=None):
        """The speaker's view: stable data, the conversation by roles, a cache point, then the clock."""
        own = self.teller.speaker_id if role == TELLER else self.listener.speaker_id
        items = [
            dict(role="user", content=[_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))])
        ]
        if role == TELLER:
            items[0]["content"].append(_text(OPENING))
        for index, row in enumerate(self.rows, start=1):
            mine = row["speaker"] == own
            if row["text"] is None:
                text = SILENT if mine else SILENCE_NOTE
            else:
                text = ("[" + row["starts"] + "]\n" if mine and row["starts"] else "") + row["text"]
            speaker = "assistant" if mine else "user"
            piece = (_said if mine else _text)(text)
            if items[-1]["role"] == speaker:
                items[-1]["content"].append(piece)
            else:
                items.append(dict(role=speaker, content=[piece]))
            if role == TELLER and index == self.opening_rows:
                if items[-1]["role"] != "user":
                    items.append(dict(role="user", content=[]))
                items[-1]["content"].append(
                    _text("[Both hosts are on air. Bring the audience into today's subject.]")
                )
        if items[-1]["role"] != "user":
            raise ValueError("recording_turn_without_incoming_speech")
        items[-1]["content"][-1]["prompt_cache_breakpoint"] = BREAKPOINT.copy()
        if listener_opening and role == LISTENER and len(self.rows) == 1:
            items[-1]["content"].append(_text(listener_opening))
        if opening_direction and role == TELLER and not self.rows:
            items[-1]["content"].append(_text(opening_direction))
        if role == TELLER:
            items[-1]["content"].append(
                _text("[Studio clock] " + json.dumps(self.clock(), ensure_ascii=False))
            )
        return items


def _text(text):
    return dict(type="input_text", text=text)


def _said(text):
    return dict(type="output_text", text=text)


def data(base, spec):
    hosts = [host.model_dump(mode="json", exclude={"voice_id"}) for host in spec.hosts.hosts]
    view = dict(base, situation=spec.hosts.situation, hosts=hosts)
    if spec.hosts.show_title is not None:
        view["show_title"] = spec.hosts.show_title
    return view
