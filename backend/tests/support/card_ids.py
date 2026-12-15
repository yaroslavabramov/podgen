"""Shared card ids test inputs and helpers."""

import json
from copy import deepcopy
from pathlib import Path

from podgen.runtime.models.contracts import WireReply
from podgen.writing.card_authoring import upgrade_shared
from tests.author_responses import author_response, read_work
from tests.support.editorial_independence import invoke, payload, prepare
from tests.support.independent_readings import ReadingProvider

ROOT = Path(__file__).resolve().parents[3]


def legacy():
    return json.loads((ROOT / "evals/editorial-inputs/v1/snow-pump/shared.json").read_text())


class CardProvider(ReadingProvider):
    def __init__(self, chosen, correction, *, bad_plan=False, bad_fact=False):
        super().__init__(("revise", "keep"))
        self.chosen, self.correction, self.bad_plan, self.bad_fact = chosen, correction, bad_plan, bad_fact

    def submit(self, body, *, client_request_id):
        reply = super().submit(body, client_request_id=client_request_id)
        stage = body["metadata"]["podgen_stage"]
        response = json.loads(reply.body)
        content = response["output"][0]["content"][0]
        output = read_work(body, content["text"])
        if stage == "plan":
            refs = ["Cforeign" if self.bad_plan else self.chosen]
            output["plan"]["opening"]["material_refs"] = refs
            for act in output["plan"]["acts"]:
                act["material_refs"] = refs
            self.upstream.plan = deepcopy(output)
        if stage == "draft":
            output["utterances"].append(
                dict(speaker=output["utterances"][0]["speaker"], text="Вторая конкретная мысль для проверки.")
            )
            self.upstream.script = deepcopy(output)
        if stage == "fact-review":
            first = output["findings"][0]
            first["support_labels"] = ["Cforeign" if self.bad_fact else self.correction]
            second = deepcopy(first)
            second["support_labels"] = [self.chosen]
            second["anchors"] = [
                dict(utterance_index=1, quote=payload(body)["script"]["utterances"][1]["text"])
            ]
            second["observation"] = "Второе независимое замечание."
            output["findings"].append(second)
        content["text"] = author_response(body, output)
        return WireReply(json.dumps(response, ensure_ascii=False).encode())


def admitted(data, own_dataset, tmp_path, monkeypatch):
    prefix, common, own, mapping, _ = prepare(own_dataset, "snow-pump", tmp_path, monkeypatch)
    original, _ = upgrade_shared(data)
    packet = deepcopy(original)
    chosen = packet["dossier"]["knowledge_cards"][0]["card_id"]
    correction = packet["dossier"]["knowledge_cards"][1]["card_id"]
    packet["dossier"]["knowledge_cards"].reverse()
    for card in packet["dossier"]["knowledge_cards"][:]:
        if card["card_id"] in (chosen, correction):
            card.update(label="Два одинаковых имени", title="Два одинаковых заголовка")
    path, ref = tmp_path / "v2.json", tmp_path / "v2-ref.json"
    raw = (json.dumps(packet, ensure_ascii=False, indent=3) + "\n").encode()
    path.write_bytes(raw)
    assert invoke(prefix, "editorial-import", input=path, source_map=mapping, out=ref) == 0
    again = tmp_path / "v2-again-ref.json"
    assert invoke(prefix, "editorial-import", input=path, source_map=mapping, out=again) == 0
    assert again.read_bytes() == ref.read_bytes()
    for command in (common, own):
        command.update(author_ref="@" + str(ref), review_mode="independent-readings/1")
    return prefix, common, own, mapping, packet, original, chosen, correction, ref, raw
