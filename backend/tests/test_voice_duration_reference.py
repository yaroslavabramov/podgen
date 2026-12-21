"""Saved metadata calibration, compact real requests and historical serialization."""

from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from podgen.audio.duration_reference import VoiceDurationEstimate
from podgen.audio.synthesis.contracts import SparseDirection, SynthesisProfile
from podgen.domain.canonical import digest
from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import ContractError
from podgen.episodes.production.contracts import ProductionConfig
from podgen.episodes.production.duration_reference import resolve, validate
from podgen.episodes.production.progress import initial_checkpoint
from podgen.episodes.production.topic import assignment
from podgen.research.materials.assignment import Assignment
from podgen.runtime.editorial.outcome import decide
from podgen.runtime.editorial.turns import request_payload
from podgen.runtime.editorial.workflow import response_schema
from podgen.runtime.requests.role_request import compile_reading_request, compile_role_request
from podgen.web.casting.compilation import compile_production, default_cast
from podgen.web.profiles import Preset
from podgen.writing.duration_views import solo_budget
from tests.support.show_hosts import settings
from tests.support.v5_role_wire import fixture


def synthesis():
    return SynthesisProfile(provider="gemini", model_id="gemini-3.8-flash-tts", voice_id="ru-ru-concierge-1")


def estimate():
    return VoiceDurationEstimate(
        synthesis=synthesis(),
        direction=SparseDirection(),
        script_word_count=1653,
        sample_frames=35122560,
        sample_rate_hz=48000,
    )


def studio_preset():
    raw = settings().model_dump(mode="json")
    raw["audio_profile"]["synthesis"] = synthesis().model_dump(mode="json")
    raw["duration_reference"] = {"estimate": estimate().model_dump(mode="json")}
    return Preset("studio", "Studio", ProductionConfig(run_id=uuid4(), topic="Topic", settings=raw))


def test_cast_change_freezes_the_new_voice_rate_without_retiming_older_jobs():
    preset = studio_preset()
    cast = default_cast(preset)
    cast.hosts[0].voice_id = "Puck"
    config = compile_production(
        preset,
        dict(cast=cast, audience="Listeners"),
        run_id=uuid4(),
        topic="Topic",
        minutes=30,
        cutoff="2026-12-18",
    )
    assert config.settings.duration_reference is None
    progress = initial_checkpoint(config)
    measured = assignment(config, progress=progress).duration_estimate
    assert measured == assignment(config).duration_estimate
    assert measured.words_for(1800) == 4360
    assert measured.seconds_for(2610) == 1078
    assert solo_budget(assignment(config)) == dict(minimum_words=3924, target_words=4360)
    assert assignment(preset.config).duration_estimate.words_for(1800) == 4066
    assert assignment(config, progress={}).duration_estimate is None
    with pytest.raises(ContractError, match="voice_or_direction_mismatch"):
        assignment(config, progress={"studio_duration": estimate().model_dump(mode="json")})


@pytest.mark.parametrize(
    "profile",
    [dict(voice_id="unmeasured"), dict(output_language="en"), dict(options={"speed": 1.2})],
)
def test_studio_recording_requires_the_exact_synthesis_profile(profile):
    raw = studio_preset().config.model_dump(mode="json")
    raw["settings"].pop("duration_reference")
    raw["settings"]["audio_profile"]["synthesis"].update(profile)
    raw["output_language"] = profile.get("output_language", "ru")
    config = ProductionConfig.model_validate(raw)
    assert assignment(config, progress=initial_checkpoint(config)).duration_estimate is None


class MetadataRepo:
    """Only JSON methods exist: no object store, audio API or history traversal."""

    def __init__(self):
        self.refs = [RuntimeRef(record_kind="tool_execution", record_id=uuid4()) for _ in range(3)]
        script = dict(utterances=[dict(speaker="Host", text="One two three four")])
        common = dict(
            configuration_hash="a" * 64,
            source_ref=self.refs[2].model_dump(mode="json"),
            source_script_ref=self.refs[2].model_dump(mode="json"),
            source_script_hash=digest(script),
            coverage=dict(full_script=True, duplicates=[], gaps=[], utterances=1),
        )
        self.result = dict(
            common,
            contract="audio-assembly-result/1",
            manifest_ref=self.refs[1].model_dump(mode="json"),
            metrics=dict(full_decode=True, sample_frames=4000, sample_rate_hz=1000),
        )
        self.manifest = dict(
            common,
            contract="audio-assembly-manifest/1",
            profile=dict(synthesis=synthesis().model_dump(mode="json")),
            direction=dict(style=""),
        )
        self.script = dict(output=script)
        self.calls = []

    def get_runtime(self, project, ref):
        assert ref == self.refs[0]
        self.calls.append((ref,))
        return deepcopy(self.result)

    def get_runtime_many(self, project, refs):
        assert refs == self.refs[1:]
        self.calls.append(tuple(refs))
        return deepcopy([self.manifest, self.script])


def test_exact_saved_measurement_uses_two_bounded_authorized_reads():
    repo = MetadataRepo()
    ref = resolve(repo, uuid4(), repo.refs[0], synthesis())
    assert ref.estimate.words_for(1800) == 1800
    assert ref.estimate.seconds_for(4) == 4
    assert list(map(len, repo.calls)) == [1, 2]
    validate(repo, uuid4(), ref, synthesis())
    with pytest.raises(ContractError, match="measurement_changed"):
        validate(repo, uuid4(), ref.model_copy(update=dict(estimate=estimate())), synthesis())


@pytest.mark.parametrize(
    "change", ["voice", "options", "direction", "coverage", "digest", "decode", "frames"]
)
def test_measurement_rejects_mismatched_or_incomplete_metadata(change):
    repo = MetadataRepo()
    if change in ("voice", "options"):
        repo.manifest["profile"]["synthesis"]["voice_id" if change == "voice" else "options"] = (
            "another-voice" if change == "voice" else dict(speed=1.2)
        )
    elif change == "direction":
        repo.manifest["direction"]["style"] = "whisper"
    elif change == "coverage":
        for row in (repo.result, repo.manifest):
            row["coverage"]["full_script"] = False
    elif change == "digest":
        repo.script["output"]["utterances"][0]["text"] = "Changed"
    elif change == "decode":
        repo.result["metrics"]["full_decode"] = False
    else:
        repo.result["metrics"]["sample_frames"] = 0
    with pytest.raises((ContractError, ValidationError)):
        resolve(repo, uuid4(), repo.refs[0], synthesis())


def materials_with_estimate():
    materials, references, plan, profile, script, reader, fact, review = fixture()
    data = materials.packet.assignment.model_dump(mode="json")
    data.update(
        format="solo",
        output_language="ru",
        duration=dict(min_seconds=1800, target_seconds=1800, max_seconds=1980),
    )
    data["duration_estimate"] = estimate().model_dump(mode="json")
    assignment = Assignment.model_validate(data)
    packet = materials.packet.model_copy(update=dict(assignment=assignment))
    return replace(materials, packet=packet), plan, profile, script, reader, fact, review


@pytest.mark.parametrize("stage", ["plan", "plan-review", "plan-revise", "draft", "reader-review", "revise"])
def test_real_production_compilers_expose_only_the_derived_duration_context(stage):
    materials, plan, profile, script, reader, fact, review = materials_with_estimate()
    schema = response_schema("draft")
    common = dict()
    if stage in ("reader-review", "revise"):
        body = compile_reading_request(
            uuid4(),
            stage,
            profile,
            materials,
            "English instructions",
            schema,
            script=script,
            approved_plan=plan,
            readings=dict(reader=reader, fact=fact),
            decision=dict(recommendation="revise"),
            **common,
        )
    else:
        inputs = (
            dict(approved_plan=plan)
            if stage == "draft"
            else ({} if stage == "plan" else dict(candidate=plan))
        )
        if stage == "plan-revise":
            inputs["plan_review"] = review
        body = compile_role_request(
            uuid4(),
            stage,
            profile,
            materials,
            "English instructions",
            schema,
            **common,
            **inputs,
        )
    payload = request_payload(body)
    timing = payload["duration_context"]
    assert timing["estimated_word_target"] == 4066
    assert "audio_measured" not in timing
    if stage in ("reader-review", "revise"):
        words = sum(len(row["text"].split()) for row in script["utterances"])
        assert timing["current_text"] == {"word_count": words}
        assert timing[
            "estimated_current_seconds"
        ] == materials.packet.assignment.duration_estimate.seconds_for(words)
    else:
        assert "current_text" not in timing
    if stage == "draft":
        assert sum(act["suggested_words"] for act in payload["story"]["acts"]) == 4066
        assert all("suggested_words" not in act for act in plan["plan"]["acts"])
    import json

    encoded = json.dumps(payload)
    for private in (
        "duration_estimate",
        "sample_frames",
        "voice_id",
        "script_word_count",
        "reference_recording",
    ):
        assert private not in encoded


def test_target_is_flexible_but_shortfall_cannot_waive_editorial_work():
    version = dict(utterances=[dict(speaker="Narrator", text="One two three.")])
    manifest = dict(
        command=dict(max_script_revisions=2, episode_editorial_policy="episode-editorial/1"),
        stages=["revise-1", "revise-2", "revise-3"],
        solo_word_budget=dict(minimum_words=3, target_words=4),
    )
    reviews = {
        role: dict(
            recommendation="keep",
            findings=[],
            research_requests=[],
            audit=dict(judgments=[]),
            finding_links=[],
        )
        for role in ("reader", "fact")
    }
    decision, status = decide(manifest, 0, reviews, version)
    assert status == "keep" and "shortfall" not in decision

    version["utterances"][0]["text"] = "One two."
    decision, status = decide(manifest, 0, reviews, version)
    assert status is None and decision["shortfall"]["current_words"] == 2
    decision, status = decide(manifest, 1, reviews, version)
    assert status is None and decision["shortfall"]["target_words"] == 4
    decision, status = decide(manifest, 2, reviews, version)
    assert status == "keep" and decision["shortfall"]["current_words"] == 2
    reviews["fact"]["recommendation"] = "needs_material"
    assert decide(manifest, 1, reviews, version)[1] == "needs_material"
    reviews["fact"].update(
        recommendation="revise",
        revision_scope=dict(scale="local"),
        findings=[dict(priority="important", anchors=[dict(utterance_index=0, quote="two")])],
        finding_links=[dict(finding_index=0, decision_ids=[])],
    )
    for index in (0, 1):
        decision, status = decide(manifest, index, reviews, version)
        assert status is None and decision["shortfall"] == dict(
            current_words=2, minimum_words=3, target_words=4
        )
    assert decide(manifest, 2, reviews, version)[1] == "revision_limit_exhausted"
    version["utterances"][0]["text"] = "One two three."
    assert decide(manifest, 2, reviews, version)[1] is None
    assert decide(manifest, 3, reviews, version)[1] == "revision_limit_exhausted"
    reviews["fact"]["revision_scope"]["scale"] = "sequence"
    assert decide(manifest, 2, reviews, version)[1] == "revision_limit_exhausted"


def test_old_assignment_shape_and_language_scope():
    materials, *_ = fixture()
    assignment = materials.packet.assignment
    raw = assignment.model_dump(mode="json")
    assert "duration_estimate" not in raw
    assert Assignment.model_validate(dict(raw, duration_estimate=None)).model_dump(mode="json") == raw
    for language in ("zh", "ja"):
        with pytest.raises(ValidationError, match="duration_estimate_assignment_mismatch"):
            Assignment.model_validate(
                dict(
                    raw,
                    format="solo",
                    output_language=language,
                    duration_estimate=estimate().model_dump(mode="json"),
                )
            )


def test_actual_targeted_research_request_omits_internal_estimate():
    import json

    from podgen.research.hosted import provider
    from podgen.research.line import pinning
    from podgen.research.line.commissions import commission
    from podgen.research.materials.followup import configuration

    materials, *_ = materials_with_estimate()
    config = configuration(
        uuid4(),
        materials,
        dict(question="Question", reason="Reason"),
        commission(pinning.VERSION, bound=False),
        None,
    )
    expected = materials.packet.assignment.model_dump(mode="json")
    expected.pop("duration_estimate")
    assert config.assignment["episode_assignment"] == expected
    assert "duration_estimate" not in json.dumps(provider.prepare(config))


@pytest.mark.parametrize("stage", ["plan", "plan-review", "plan-revise"])
def test_production_preview_uses_unchanged_behavior_with_new_estimate(stage):
    from podgen.runtime.evaluation.preview import preview_request

    materials, plan, profile, _, _, _, review = materials_with_estimate()
    profile.model_revision_or_alias = "gpt-6.1-terra" if stage == "plan-review" else "gpt-6.1-sol"
    profile.context_limit = 200000
    profile.output_limit = 24576
    profile.generation_parameters["reasoning"]["effort"] = "medium"
    inputs = {} if stage == "plan" else dict(candidate=plan)
    if stage == "plan-revise":
        inputs["plan_review"] = review
    body = preview_request(uuid4(), stage, profile, materials, **inputs)
    assert request_payload(body)["duration_context"]["estimated_word_target"] == 4066


@pytest.mark.parametrize("language", ["zh", "ja"])
def test_reference_contract_rejects_unsupported_unit_before_preparation(language):
    # Even a future expanded synthesis contract must not admit unsupported units.
    profile = synthesis().model_copy(update=dict(output_language=language))
    with pytest.raises(ValidationError, match="duration_estimate_requires_word_count_language"):
        VoiceDurationEstimate(
            synthesis=profile,
            direction=SparseDirection(),
            script_word_count=4,
            sample_frames=4000,
            sample_rate_hz=1000,
        )
