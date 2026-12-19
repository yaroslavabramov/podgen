"""A dialogue recorded turn by turn: speakers' role views, the studio clock and the spoken script.

Each agent sees its own earlier words as its own (assistant) turns and the other host's words as the
incoming side of the conversation, and answers in plain speech. Stable data comes first and the clock
last, so the cached prefix grows with the conversation.
"""

import json
from copy import deepcopy
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import Field

from podgen.domain.contracts.common import Contract
from podgen.writing.prompts.text import text as prompt_text

from .act_labels import END, MARKER, SILENT
from .duration_views import act_word_shares
from .hosts import ShowHosts

VERSION = "conversation-recording/1"
TELLER, LISTENER = "record-teller", "record-listener"
OPENING = prompt_text("recording", "teller.opening")
SILENCE_NOTE = prompt_text("recording", "silence_note")
BREAKPOINT = {"mode": "explicit"}
# The planner's bookkeeping of opened and addressed expectations; a teller would announce it aloud.
PLANNER_BOOKKEEPING = ("promises_opened", "promises_addressed")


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
    """The approved episode range covers everything both hosts say, including transitions."""
    plan = accepted_plan["plan"]
    span = plan["duration_strategy"]["estimated_seconds_range"]
    seconds = Decimal(span["min_seconds"] + span["max_seconds"]) / 2
    target = int((seconds * Decimal(words_per_second)).to_integral_value(rounding=ROUND_HALF_UP))
    acts = plan["acts"]
    return dict(zip((act["act_id"] for act in acts), act_word_shares(acts, target), strict=True))


def words(text):
    return len(text.split())


def parse_teller(text, acts):
    """Paragraphs separated by blank lines; `[A3]` on its own line starts an act; `[END]` closes the episode."""
    text = text.strip()
    complete = text.endswith(END)
    speech = text.removesuffix(END)
    if END in speech:
        raise ValueError("recording_speech_after_end")
    paragraphs, lines, act = [], [], None
    for line in [*speech.splitlines(), ""]:
        token = line.strip()
        marker = MARKER.fullmatch(token)
        if token and not marker:
            if SILENT in token or any(match[1] in acts for match in MARKER.finditer(token)):
                raise ValueError("recording_teller_marker_mixed_with_speech")
            lines.append(line)
            continue
        if lines:
            paragraphs.append(dict(act=act, text="\n".join(lines).strip()))
            lines, act = [], None
        if marker:
            act = marker.group(1)
            if act not in acts:
                raise ValueError("recording_unknown_act")
    if not paragraphs:
        raise ValueError("recording_teller_said_nothing")
    return dict(paragraphs=paragraphs, episode_complete=complete)


def parse_listener(text):
    value = text.strip()
    if value == SILENT:
        return dict(speak=False, text="")
    if SILENT in value or END in value or not value:
        raise ValueError("recording_listener_marker_mixed_with_speech")
    return dict(speak=True, text=value)


class Conversation:
    """Turns rebuilt deterministically from saved outputs; queued paragraphs are not spoken."""

    def __init__(self, spec, accepted_plan):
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

    def teller_output(self, output):
        self.queue = [dict(p) for p in output["paragraphs"]]
        self.complete_after_queue = output["episode_complete"]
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

    def messages(self, role, data):
        """The speaker's view: stable data, the conversation by roles, a cache point, then the clock."""
        own = self.teller.speaker_id if role == TELLER else self.listener.speaker_id
        items = [
            dict(role="user", content=[_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))])
        ]
        if role == TELLER:
            items[0]["content"].append(_text(OPENING))
        for row in self.rows:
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
        if items[-1]["role"] != "user":
            raise ValueError("recording_turn_without_incoming_speech")
        items[-1]["content"][-1]["prompt_cache_breakpoint"] = BREAKPOINT.copy()
        if role == TELLER:
            items[-1]["content"].append(
                _text(
                    prompt_text("recording", "clock").format(
                        clock=json.dumps(self.clock(), ensure_ascii=False)
                    )
                )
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
