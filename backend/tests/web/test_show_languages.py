"""Independent product choices, pinned language and language-specific native audio."""

import json

from podgen.audio.fidelity.routing import ENGLISH_RULE, assign
from podgen.audio.recognition.contracts import RecognitionProfile
from podgen.audio.recognition.fish import prepare as recognition_request
from podgen.audio.synthesis.contracts import MODELS, SynthesisInput
from podgen.runtime.models.contracts import WireReply
from podgen.web.casting.samples import specification
from podgen.web.config import Preset
from podgen.web.languages import localize, variants
from podgen.writing.recording import TELLER
from tests.support.casting import ConversationProvider


def test_language_variants_preserve_existing_pins_and_recognition_settings(web):
    _, store, config, production = web
    original = config.presets["local"]
    old = original.fingerprint
    raw = production.model_dump(mode="json")
    raw["settings"]["audio_profile"]["synthesis"].update(provider="gemini", model_id=MODELS["gemini"])
    base = Preset("gemini", "Operator profile", type(production).model_validate(raw))
    expanded = variants({base.id: base}, ["ru", "en"])
    assert expanded[base.id].fingerprint == base.fingerprint and original.fingerprint == old
    english = expanded["gemini~en-v1"]
    assert (
        english.config.output_language
        == english.config.settings.audio_profile.synthesis.output_language
        == "en"
    )
    assert english.config.settings.duration_reference is None
    assert localize(english, "en") is english
    ru = specification(store, base, "Kore")
    en = specification(store, english, "Kore")
    assert ru[0] != en[0]
    assert ru[2].source.output_language == "ru" and en[2].source.output_language == "en"
    assert en[2].source.utterances[0].text.startswith("Hello!")
    fields, _ = recognition_request(RecognitionProfile(language="en"), b"fixture")
    assert (
        fields["fields"]["language"] == "en"
        and fields["adapter_version"] == "fish-unprompted-recognition-en/1"
    )
    # Default Russian serialization remains identical and does not acquire language variants.
    assert SynthesisInput.model_validate(ru[2].source.model_dump(mode="json")).output_language == "ru"


class EnglishProvider(ConversationProvider):
    def submit(self, body, *, client_request_id):
        role = body["metadata"].get("podgen_recording_role")
        if not role:
            return super().submit(body, client_request_id=client_request_id)
        self.requests.append(body)
        own = [m for m in body["input"] if m.get("role") == "assistant"]
        brief = json.loads(body["input"][0]["content"][0]["text"])
        if role == "record-opening":
            assert brief["output_language"] == "en"
            teller, listener = (h["speaker"] for h in brief["hosts"])
            text = json.dumps(
                dict(
                    utterances=[
                        dict(speaker=listener, text="Welcome to the show."),
                        dict(speaker=teller, text="Good to be here."),
                    ]
                )
            )
        elif role == TELLER:
            clock = json.loads(body["input"][-1]["content"][-1]["text"].removeprefix("[Studio clock] "))
            act = clock["current_act"]
            text = (
                f"[{act}]\nLena wanted to leave early.\n\nSasha stopped for coffee."
                if not any("Lena wanted" in str(m) for m in own)
                else "They missed the last train. Next time they left earlier.\n[END]"
            )
        else:
            text = (
                "[SILENT]"
                if any("Why did they miss" in str(m) for m in own)
                else "Why did they miss the train?"
            )
        return WireReply(
            json.dumps(
                dict(
                    id="resp_en_" + str(len(self.requests)),
                    status="completed",
                    model=body["model"],
                    metadata=body["metadata"],
                    output=[
                        dict(type="message", role="assistant", content=[dict(type="output_text", text=text)])
                    ],
                    usage=dict(input_tokens=100, output_tokens=100),
                )
            ).encode()
        )


def test_english_audio_review_never_applies_russian_phonetic_equivalence():
    # Different English words with the same coarse Russian sound must stay reviewable.
    item = dict(
        kind="script_discrepancy",
        expected_tokens=[dict(normalized="cat", text="cat")],
        recognized_tokens=[dict(normalized="kat", text="kat")],
    )
    assign([item], ENGLISH_RULE)
    assert item["review_route"] == "user_confirmation"


def test_english_numbers_are_compared_as_spoken_without_russian_forms():
    from podgen.audio.fidelity.alignment import align, provenance
    from podgen.audio.fidelity.tokens import tokens

    for spoken in ["twenty-five", "one hundred and twenty-five", "one hundred twenty-five"]:
        value = "25" if spoken == "twenty-five" else "125"
        opcodes, equivalences = align(tokens(spoken), tokens(value), language="en")
        assert all(row[0] in ("equal", "equivalent") for row in opcodes)
        assert equivalences[0]["rule"] == "num2words-en-integer-forms/1"
    assert provenance("ru")["integer_rule"] == "num2words-ru-integer-forms/1"


def test_english_verification_persists_validated_report_and_reuses_receipt(monkeypatch):
    from podgen.audio.http import HttpReceipt
    from podgen.runtime.recording.fidelity.contracts import prefix
    from podgen.runtime.recording.fidelity.service import reprocess, run
    from tests.support.audio_fidelity_evaluation import ASR, setup

    journal, original = setup(monkeypatch)
    config = original.model_copy(update=dict(recognition=RecognitionProfile(language="en")))
    response = HttpReceipt(
        200,
        {"content-type": "application/json"},
        json.dumps(
            dict(
                text="A short story.",
                duration=5,
                segments=[dict(text="A short story.", start=0, end=2)],
                request_id="english-fixture",
            )
        ).encode(),
        20,
    )
    transport = ASR(response=response)
    assert run(journal, config, transport) == "candidates_generated"
    key = prefix(config.audit_id)
    assert journal.get(key + ":manifest")["configuration"]["recognition"]["language"] == "en"
    assert run(journal, config, transport) == "candidates_generated"
    assert reprocess(journal, config, "Verify saved English report") == "candidates_generated"
    assert len(transport.calls) == 1
