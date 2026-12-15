"""Shared dialogue recording test inputs and helpers."""

import json
from uuid import uuid4

from podgen.runtime.models.contracts import WireReply
from podgen.writing.recording import (
    TELLER,
)
from podgen.writing.recording_opening import OPENING_ROLE
from tests.research_material_provider import ResearchProvider

HOSTS = dict(
    revision_id=str(uuid4()),
    words_per_second="2.5",
    situation="Pavel prepared today's story and tells it to Anna, who hears it for the first time.",
    hosts=[
        dict(
            speaker_id="ПАВЕЛ", display_name="Павел", role="teller", character="calm", voice_id="pavel-voice"
        ),
        dict(
            speaker_id="АННА",
            display_name="Анна",
            role="listener",
            character="quick and direct",
            knowledge_boundary="what an educated person knows",
            voice_id="anna-voice",
        ),
    ],
)


class Studio(ResearchProvider):
    """Plans, readings and revisions as usual; the draft is a recorded conversation."""

    def submit(self, body, *, client_request_id):
        role = body["metadata"].get("podgen_recording_role")
        if role is None:
            return super().submit(body, client_request_id=client_request_id)
        self.requests.append(body)
        incoming = [m for m in body["input"] if m["role"] == "user"]
        own = [m for m in body["input"] if m["role"] == "assistant"]
        stable = json.loads(body["input"][0]["content"][0]["text"])
        if role == OPENING_ROLE:
            second, first = stable["hosts"]
            text = json.dumps(
                dict(
                    utterances=[
                        dict(speaker=first["speaker"], text="Мы в эфире."),
                        dict(speaker=second["speaker"], text="Привет, Анна."),
                    ]
                )
            )
        elif role == TELLER:
            assert "promises_opened" not in json.dumps(stable["story"])
            clock = json.loads(body["input"][-1]["content"][-1]["text"].removeprefix("[Studio clock] "))
            act = clock["current_act"]
            text = (
                f"[{act}]\nПавел начинает.\n\nВторой абзац, который Анна перебьёт."
                if len(own) == 1
                else "Павел заканчивает.\n[END]"
            )
        else:
            assert "story" not in stable  # the listener hears only the conversation
            text = "[SILENT]" if len(own) > 1 else "А почему так?"
        assert ("format" in body["text"]) == (role == OPENING_ROLE) and incoming
        return WireReply(
            json.dumps(
                dict(
                    id="resp_rec_" + str(len(self.requests)),
                    status="completed",
                    model=body["model"],
                    metadata=body["metadata"],
                    output=[
                        dict(type="message", role="assistant", content=[dict(type="output_text", text=text)])
                    ],
                    usage=dict(input_tokens=100, output_tokens=20),
                ),
                ensure_ascii=False,
            ).encode()
        )
