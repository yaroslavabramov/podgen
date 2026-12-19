"""Shared dialogue recording test inputs and helpers."""

import json
from uuid import uuid4

from podgen.runtime.models.contracts import WireReply
from podgen.writing.recording import LISTENER, TELLER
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

    def speech(self, role, turn, act):
        if role == LISTENER:
            return "А почему так?" if turn == 0 else "[SILENT]"
        if turn == 0:
            return f"[{act}]\nПавел начинает.\n\nВторой абзац, который Анна перебьёт."
        return "Павел заканчивает.\n[END]"

    def submit(self, body, *, client_request_id):
        role = body["metadata"].get("podgen_recording_role")
        if role is None:
            return super().submit(body, client_request_id=client_request_id)
        self.requests.append(body)
        incoming = [m for m in body["input"] if m["role"] == "user"]
        own = [m for m in body["input"] if m["role"] == "assistant"]
        stable = json.loads(body["input"][0]["content"][0]["text"])
        assert "format" not in body["text"] and incoming
        act = None
        if role == TELLER:
            assert "promises_opened" not in json.dumps(stable["story"])
            clock = json.loads(body["input"][-1]["content"][-1]["text"].removeprefix("[Studio clock] "))
            act = clock["current_act"]
        else:
            assert role == LISTENER and "story" not in stable
        text = self.speech(role, len(own), act)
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
