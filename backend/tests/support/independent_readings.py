"""Shared independent readings test inputs and helpers."""

import json
from copy import deepcopy

from podgen.runtime.models.contracts import WireReply
from tests import FIXTURES
from tests.author_responses import author_response, script_calls
from tests.independent_planner_provider import IndependentPlannerProvider
from tests.support.editorial_independence import invoke, payload, prepare


class ReadingProvider:
    fill_shortfall = True

    def __init__(self, decisions=("keep",), *, invalid=None, fact_need=False):
        self.decisions = decisions
        self.invalid, self.fact_need = invalid, fact_need
        self.requests = []
        self.upstream = IndependentPlannerProvider()

    def submit(self, body, *, client_request_id):
        self.requests.append(deepcopy(body))
        stage = body["metadata"]["podgen_stage"]
        data = payload(dict(body, input=body["input"][:1])) if stage.startswith("revise-") else payload(body)
        if stage.startswith("plan") or stage == "draft":
            return self.upstream.submit(body, client_request_id=client_request_id)
        if body["text"]["format"]["name"] == "anchor_choices":
            result = dict(
                choices=[
                    dict(anchor_id=a["anchor_id"], selector_id=a["selector_ids"][0])
                    for a in data["invalid_anchors"]
                ]
            )
        elif stage.startswith("revise"):
            result = dict(
                utterances=[
                    {k: v for k, v in row.items() if k != "index"} for row in data["script"]["utterances"]
                ]
            )
            result["utterances"][0]["text"] += " Исправленная тестовая связка."
            operation = data.get("revision_operation")
            if operation:
                frame = data.get("editorial_frame", {})
                composition = dict(
                    main_question=frame.get("main_question", "Тестовый вопрос."),
                    listener_promise=frame.get("listener_promise", "Тестовое обещание."),
                    route_summary=frame.get("route_summary", "Тестовый маршрут."),
                    decisions=["Синтетическое решение о композиции."],
                )
                if operation["mode"] == "targeted":
                    target = next(t for t in operation["targets"] if "text" in t)
                    result = dict(
                        edits=[
                            dict(
                                operation="replace",
                                target_id=target["target_id"],
                                text=target["text"] + " Исправленная тестовая связка.",
                            )
                        ],
                        composition_update=None,
                    )
                elif operation["mode"] == "sequence":
                    selected = operation["sequences"][0]
                    rows = [
                        dict(speaker=r["speaker"], text=r["text"])
                        for r in data["script"]["utterances"][
                            selected["first_utterance_index"] : selected["last_utterance_index"] + 1
                        ]
                    ]
                    rows[0]["text"] += " Исправленная тестовая последовательность."
                    result = dict(
                        sequences=[dict(range_id=selected["range_id"], utterances=rows)],
                        edits=[],
                        composition=composition,
                    )
                else:
                    phase = operation.get("phase")
                    first = body["metadata"]["podgen_source_turn"] == "0"
                    rows = result["utterances"]
                    if first and phase != "expand":
                        change = dict(index=0, quote=None, replacement=rows[0]["text"])
                        return script_calls(body, [("replace_text", change)])
                    last = body["input"][-1]
                    if first:
                        receipt = dict(version=0, **operation)
                    elif last.get("role") == "user":
                        receipt = json.loads(last["content"][0]["text"])["unfinished_revision"]
                    else:
                        receipt = json.loads(last["output"])
                    assert "error" not in receipt
                    if phase == "repair" and receipt.get("updated") == 0:
                        return script_calls(body, [("finish_edits", dict(version=receipt["version"]))])
                    if self.fill_shortfall and (remaining := receipt.get("words_missing")):
                        inserted = []
                        for index in range(0, remaining, 20):
                            text = f"Observation {index} in the chronology of the investigation. " * 3
                            inserted.append(
                                dict(
                                    speaker=rows[0]["speaker"],
                                    text=" ".join(text.split()[: min(20, remaining - index)]),
                                )
                            )
                        return script_calls(
                            body, [("insert_text", dict(before_index=None, utterances=inserted))]
                        )
                    result = dict(version=receipt["version"], composition_update=composition)
        else:
            index = int(stage.rsplit("-", 1)[1]) if stage[-1].isdigit() else 0
            decision = self.decisions[min(index, len(self.decisions) - 1)]
            reader = stage.startswith("reader")
            quote = data["script"]["utterances"][0]["text"]
            anchor = dict(utterance_index=999 if stage == self.invalid else 0, quote=quote)
            finding = dict(
                dimension="transition" if reader else "factuality",
                priority="important",
                anchors=[anchor],
                observation="Сохранённое замечание читателя."
                if reader
                else "Сохранённая фактическая оговорка.",
                requested_change="Исправить связь." if reader else "Сохранить точный предел вывода.",
                preserve=["Существенное ограничение."],
            )
            if not reader:
                support = data.get("support", data.get("context"))[-1]
                finding["support_labels"] = [support.get("card_id", support["label"])]
            need = self.fact_need and not reader
            result = dict(
                reading_mode="script_only" if reader else "informed",
                listener_answer="COLD_REVIEW_SECRET" if reader else "FACT_REVIEW_SECRET",
                important_limits=["Полная существенная оговорка."],
                strengths=[
                    dict(
                        anchors=[dict(utterance_index=0, quote="Non-exact quoted wording")],
                        reason="Сохраняем сильное место.",
                    )
                ]
                if stage == self.invalid
                else [],
                findings=[finding] if decision == "revise" or stage == self.invalid else [],
                research_requests=[
                    dict(
                        anchors=[anchor],
                        question="Каково основание?",
                        why_needed="Без него невозможно закончить ответ.",
                    )
                ]
                if need
                else [],
                duration_note="Длительность не измерена.",
                recommendation="needs_material" if need else decision,
            )
        if (
            stage.startswith(("reader-review", "fact-review"))
            and "revision_scope" in body["text"]["format"]["schema"]["properties"]
        ):
            if self.invalid == stage:
                result["recommendation"] = "revise"
            result["revision_scope"] = dict(
                scale="local" if result["recommendation"] == "revise" else "none",
                reason="Синтетическое редакционное решение для теста; не измерение качества.",
                anchors=[dict(utterance_index=0, quote=quote)]
                if result["recommendation"] == "revise"
                else [],
            )
            if any(
                "dependent_passages" in definition.get("properties", {})
                for definition in body["text"]["format"]["schema"].get("$defs", {}).values()
            ):
                result["revision_scope"]["dependent_passages"] = []
        return WireReply(
            json.dumps(
                dict(
                    id="resp_" + stage,
                    status="completed",
                    anthropic_content=[dict(type="text", text=author_response(body, result))],
                    model=body["model"],
                    metadata=body["metadata"],
                    output=[
                        dict(
                            type="message",
                            role="assistant",
                            content=[dict(type="output_text", text=author_response(body, result))],
                        )
                    ],
                    usage=dict(input_tokens=100, output_tokens=100),
                ),
                ensure_ascii=False,
            ).encode()
        )


def setup_review(dataset, directory, monkeypatch):
    prefix, common, _, _, _ = prepare(dataset, "snow-pump", directory, monkeypatch)
    script = json.loads((FIXTURES / "scripts/snow-draft.json").read_text())
    source, ref = directory / "script.json", directory / "script-ref.json"
    source.write_text(json.dumps(script, ensure_ascii=False))
    assert invoke(prefix, "script-import", file=source, out=ref) == 0
    common["initial_script_ref"] = "@" + str(ref)
    return prefix, common, script
