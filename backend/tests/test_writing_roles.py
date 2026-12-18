import hashlib
import json
import re
from importlib.resources import files

import pytest
from pydantic import ValidationError

from podgen.writing.prompts import composition
from podgen.writing.roles import (
    EditorialFeedback,
    WriteOutput,
    role_instructions,
)


@pytest.mark.parametrize(
    "stage,resource",
    [("draft", "author.md"), ("review", "script-editor.md"), ("revise", "script-revision.md")],
    ids=["draft", "review", "revise"],
)
@pytest.mark.parametrize("format", ["solo", "dialogue"])
def test_all_role_instructions_use_complete_packaged_resources(
    stage, resource, format, tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    root = files("podgen.writing.prompts").joinpath("current")
    result = role_instructions(stage, format)
    assert not result.startswith("Instructions: ")
    assert not re.search(r"\b[0-9a-f]{64}\b", result)
    assert not re.search(r"[А-Яа-яЁё]", result)
    assert "output_language" in result
    assert result == composition.render(resource, format=format)
    assert "{{" not in result
    for name in ("common.md", f"{format}.md"):
        assert root.joinpath(name).read_bytes().decode("utf-8") in result


@pytest.mark.parametrize(
    "stage,format,reason",
    [
        ("other", "solo", "unknown_writing_prompt_role"),
        ("draft", "other", "unsupported_writing_prompt_context"),
        (None, "solo", "unknown_writing_prompt_role"),
    ],
    ids=["other-solo", "draft-other", "None-solo"],
)
def test_unknown_instruction_selection_fails_explicitly(stage, format, reason):
    with pytest.raises(ValueError, match=reason):
        role_instructions(stage, format)


def test_full_spoken_text_survives_json_roundtrip_without_trimming_or_length_caps():
    text = "  Начало.\n" + "Связный текст ё 😀 е\u0301.\n" * 20_000 + "Последний абзац.  "
    payload = {"utterances": [{"speaker": "host_a", "text": text}]}
    output = WriteOutput.model_validate(payload)
    restored = WriteOutput.model_validate_json(output.model_dump_json())
    assert restored.utterances[0].text == text
    assert restored.model_dump() == payload


@pytest.mark.parametrize(
    "payload",
    [
        {"utterances": []},
        {"utterances": [{"speaker": " ", "text": "Текст."}]},
        {"utterances": [{"speaker": "host_a", "text": "\n\t "}]},
        {"utterances": [{"speaker": "host_a", "text": 42}]},
        {"utterances": [{"speaker": "host_a", "text": "Текст.", "note": "Лишнее поле"}]},
        {"utterances": [{"speaker": "host_a", "text": "Текст."}], "summary": "Пересказ"},
    ],
)
def test_write_output_rejects_structural_errors(payload):
    with pytest.raises(ValidationError):
        WriteOutput.model_validate(payload)


@pytest.fixture
def feedback_payload():
    anchor = {"utterance_index": 0, "quote": "Первая мысль."}
    return {
        "reading_mode": "informed",
        "listener_answer": "Понятен вопрос, но переход к ответу не объяснён.",
        "important_limits": [],
        "strengths": [{"anchors": [anchor], "reason": "Ясное начало."}],
        "findings": [
            {
                "dimension": "transition",
                "priority": "important",
                "anchors": [anchor],
                "observation": "Следующая мысль не следует из названного действия.",
                "requested_change": "Объяснить переход перед выводом.",
                "preserve": ["Сохранить начало."],
            }
        ],
        "research_requests": [
            {
                "anchors": [anchor],
                "question": "Как обоснован переход?",
                "why_needed": "Без него нет ответа.",
            }
        ],
        "duration_note": "Аудио не представлено; длительность не измерена.",
        "recommendation": "needs_material",
    }


def test_actionable_feedback_binds_to_exact_input_and_roundtrips(feedback_payload):
    script = WriteOutput(utterances=[{"speaker": "host_a", "text": "Первая мысль.\nВторая мысль."}])
    feedback = EditorialFeedback.model_validate(feedback_payload)
    feedback.validate_against(script)
    assert EditorialFeedback.model_validate_json(feedback.model_dump_json()) == feedback


@pytest.mark.parametrize("collection", ["strengths", "findings", "research_requests"])
@pytest.mark.parametrize("mutation", ["outside", "wrong_quote"])
def test_feedback_anchor_checks_cover_all_feedback_collections(feedback_payload, collection, mutation):
    anchor = (
        {"utterance_index": 1, "quote": "Первая мысль."}
        if mutation == "outside"
        else {
            "utterance_index": 0,
            "quote": "Несуществующая цитата.",
        }
    )
    feedback_payload[collection][0]["anchors"] = [anchor]
    feedback = EditorialFeedback.model_validate(feedback_payload)
    script = WriteOutput(utterances=[{"speaker": "host_a", "text": "Первая мысль."}])
    with pytest.raises(ValueError, match="feedback_"):
        feedback.validate_against(script)


@pytest.mark.parametrize("index", [-1, True, "0"])
def test_feedback_indices_are_strict_nonnegative_integers(feedback_payload, index):
    feedback_payload["findings"][0]["anchors"][0]["utterance_index"] = index
    with pytest.raises(ValidationError):
        EditorialFeedback.model_validate(feedback_payload)


def test_keep_does_not_force_findings_or_a_rewrite(feedback_payload):
    feedback_payload.update(findings=[], research_requests=[], recommendation="keep")
    feedback = EditorialFeedback.model_validate(feedback_payload)
    assert not feedback.findings and feedback.recommendation == "keep"


def test_feedback_cannot_hide_actionable_content_in_unknown_fields(feedback_payload):
    feedback_payload["findings"][0]["preview"] = "Другое замечание."
    with pytest.raises(ValidationError):
        EditorialFeedback.model_validate(feedback_payload)


@pytest.mark.parametrize("model", [WriteOutput, EditorialFeedback])
def test_json_schema_is_closed_and_contains_no_text_length_limit(model):
    schema = model.model_json_schema()
    definitions = [schema, *schema.get("$defs", {}).values()]
    for definition in definitions:
        if definition.get("type") == "object":
            assert definition["additionalProperties"] is False
            assert set(definition["required"]) == set(definition["properties"])
    assert "maxLength" not in json.dumps(schema)
    frozen_schema_hashes = {
        "WriteOutput": "fbdd0f792bf1edf7a39dae39aa43f4c5d64de1cbc7809694eda6f3dd8b284bb5",
        "EditorialFeedback": "9ba37e9851e7f6b142dfc65cbd84ae537f5291e0aa09cbe5fc1193eb0b797edc",
    }
    encoded = json.dumps(schema, sort_keys=True, ensure_ascii=False).encode()
    assert hashlib.sha256(encoded).hexdigest() == frozen_schema_hashes[model.__name__]
