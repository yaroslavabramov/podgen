import json
from uuid import UUID

from podgen.episodes.production.prepare import prepare
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.turns import request_payload
from podgen.writing import story_planning
from podgen.writing.hosts import ShowHosts
from podgen.writing.prompts import composition
from podgen.writing.prompts.text import text as prompt_text
from podgen.writing.recording import TELLER
from tests.episode_production_support import setup_episode
from tests.support.dialogue_recording import HOSTS, Studio


def test_dialogue_episode_plans_the_story_without_its_hosts(repo, scope, producer, monkeypatch):
    studio = Studio()
    config, runner, *_ = setup_episode(
        repo, scope, producer, monkeypatch, hosts=ShowHosts.model_validate(HOSTS), models=studio
    )
    prepare(repo, scope[0], config)
    result = runner.run()
    assert result["status"] == "assembled", result.get("error_code")
    manifest = WritingJournal(repo, scope[0]).manifest(UUID(runner.progress["writing_run_id"]))
    assert "craft_reference" not in manifest
    assert manifest[story_planning.KEY] == story_planning.VERSION
    assert manifest["supplemental_research"] == "line-research/5"

    reader = next(b for b in studio.requests if b["metadata"]["podgen_stage"] == "reader-review")
    listening = request_payload(reader)
    assert listening["audience"] == prompt_text("role-views", "audience.default")
    assert not {"assignment", "craft_reference", "research_contents", "story"} & listening.keys()

    planning = [b for b in studio.requests if b["metadata"]["podgen_stage"].startswith("plan")]
    assert {b["metadata"]["podgen_stage"] for b in planning} >= {"plan", "plan-review"}
    for body in planning:
        seen = json.dumps(body, ensure_ascii=False)
        assert "АННА" not in seen and "quick and direct" not in seen
        assert "host_functions" not in seen
        first = request_payload(dict(body, input=[next(i for i in body["input"] if i.get("role") == "user")]))
        if "assignment" not in first:
            continue  # Plan editing readings receive the plan alone.
        assert first["output_language"] == config.output_language
        assert first["assignment"]["question"] == config.topic
        assert (
            not {"title", "listener_outcome", "required_topics", "output_language"}
            & first["assignment"].keys()
        )
        assert "duration_context" not in first
        assert first["assignment"]["format"] == "solo"
        assert first["assignment"]["speakers"] == [
            dict(label="ПАВЕЛ", function=story_planning.NARRATOR, speech_register="Conversational")
        ]
    review = next(b for b in planning if b["metadata"]["podgen_stage"] == "plan-review")
    assert composition.body("plan-review", "solo", sources="research") in review["instructions"]
    assert composition.read("dialogue.md") not in review["instructions"]

    teller = next(b for b in studio.requests if b["metadata"].get("podgen_recording_role") == TELLER)
    story = json.loads(teller["input"][0]["content"][0]["text"])["story"]
    assert "speaker_contributions" not in story
