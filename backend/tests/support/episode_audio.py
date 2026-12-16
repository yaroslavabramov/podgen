"""Shared episode audio test inputs and helpers."""

import json
from uuid import uuid5

from podgen.runtime.evaluation.audio.journal import AudioJournal
from podgen.runtime.models.contracts import WireReply
from tests.research_material_provider import ResearchProvider


class LongScriptProvider(ResearchProvider):
    def __init__(self, *, observations=5):
        super().__init__()
        self.observations = observations

    def submit(self, body, *, client_request_id):
        raw = super().submit(body, client_request_id=client_request_id)
        if body["metadata"]["podgen_stage"] == "draft":
            value = json.loads(raw.body)
            output = value["output"][0]["content"][0]
            result = json.loads(output["text"])
            speaker = result["result"]["utterances"][0]["speaker"]
            result["result"]["utterances"].extend(
                dict(
                    speaker=speaker,
                    text=f"Following observation {index}. "
                    + "The recorded chronology is examined in its stated context. " * 2,
                )
                for index in range(self.observations)
            )
            output["text"] = json.dumps(result)
            return WireReply(json.dumps(value).encode())
        return raw


def texts(value):
    """Every text field of a provider request body, in order."""
    if isinstance(value, dict):
        return [
            t for k, v in value.items() for t in ([v] if k == "text" and isinstance(v, str) else texts(v))
        ]
    return [t for v in value for t in texts(v)] if isinstance(value, list) else []


class Recognizer:
    """The first master carries invented sentences; a re-synthesized part says exactly its text."""

    def __init__(self, repo, project, runner, run_id, misheard=False):
        self.repo, self.project, self.runner, self.calls = repo, project, runner, []
        self.run_id, self.misheard, self.spliced = run_id, misheard, None

    def submit(self, request, body, credential):
        from podgen.audio.http import HttpReceipt
        from podgen.runtime.evaluation.audio.attempts import prefix as take_prefix

        self.calls.append(request)
        if self.spliced is not None:
            # Localization of a local replacement hears exactly its synthesis text.
            parts = [" ".join(u["text"] for u in self.spliced()["synthesis_input"]["utterances"]).split()]
        else:
            audio = AudioJournal(self.repo, self.project, uuid5(self.run_id, "audio-render/2"))
            cells = audio.get("manifest")["cells"]
            if len(self.calls) == 1:
                # Each 3-second part says its own words; the middle part also invents a sentence.
                parts = [" ".join(texts(cell["request"]["body"])).split() for cell in cells]
                parts[len(parts) // 2][1:1] = "Всё осложняется тем что крюка надо два".split()
            else:
                cell = next(c for c in cells if audio.get(take_prefix(c["cell_id"], 2) + ":prepared"))
                parts = [" ".join(texts(cell["request"]["body"])).split()]
                if self.misheard:
                    parts[0][parts[0].index("chronology")] = "chronicle"
        words, segments = [], []
        for index, said in enumerate(parts):
            step = 3 / (len(said) + 1)
            segments += [
                dict(text=w, start=index * 3 + (i + 0.2) * step, end=index * 3 + (i + 0.7) * step)
                for i, w in enumerate(said)
            ]
            words += said
        value = dict(text=" ".join(words), duration=len(parts) * 3, segments=segments, request_id="fixture")
        return HttpReceipt(200, {"content-type": "application/json"}, json.dumps(value).encode(), 20)
