"""Active Markdown composition has explicit, role-owned dependencies and byte identities."""

import hashlib

import pytest

from podgen.writing import prompts
from podgen.writing.prompts import composition
from tests.support.prompt_resources import deployed_python
from tests.support.prompt_resources import installed_package as installed_package

STAGES = ("draft", "plan", "plan-review", "plan-revise")
SNAPSHOT = f"""
import json
from podgen.writing.prompts import load_role
print(json.dumps({{stage+'/'+fmt:dict(version=p.version,body=p.body)
for fmt in ('solo','dialogue') for stage in {STAGES!r} for p in [load_role(stage,fmt)]}}))
"""


def test_planner_and_revision_have_no_implicit_format_or_common_dependencies(monkeypatch, tmp_path):
    current = tmp_path / "current"
    current.mkdir()
    (current / "planner.md").write_bytes(b"Choose the story.\r\n")
    (current / "plan-revision.md").write_bytes(b"{{include:planner.md}}\n\nRevise.\n")
    monkeypatch.setattr(composition, "files", lambda _: tmp_path)
    for format in ("solo", "dialogue"):
        assert prompts.load_role("plan", format).body == "Choose the story.\r\n"
        assert prompts.load_role("plan-revise", format).body == "Choose the story.\r\n\n\nRevise.\n"


def test_only_first_research_plan_explores_alternatives_before_choosing_the_story():
    brief, exploration, task = (
        composition.render(f"planner.md#{section}", sources="research")
        for section in ("brief", "exploration", "task")
    )
    assert "first local search to investigate a promising alternative" in exploration
    assert "Try independent leads together" in exploration
    assert "Search each distinct question separately" in exploration
    assert "read_start" in exploration
    initial = composition.body("plan", sources="research")
    revision = composition.body("plan-revise", sources="research")
    assert initial.startswith(brief + exploration + task)
    assert initial.count(exploration) == 1
    assert "Send it in a later turn" not in initial
    assert revision.index("Wait for the results") < revision.index("Send it in a later turn")
    assert "one focused question per request" in revision
    assert "Name the act and the scenes it lacks" not in revision
    assert revision.startswith(brief + task)
    assert exploration not in revision
    for role in ("plan", "plan-revise"):
        assert exploration not in composition.body(role, sources="cards")
        assert "Send it in a later turn" not in composition.body(role, sources="cards")
        assert "request_research" not in composition.body(role, sources="cards")


def test_wheel_includes_the_versioned_initial_research_brief(installed_package):
    from podgen.episodes.production import dossier

    script = """
import json
from podgen.episodes.production import dossier
print(json.dumps(dossier.instructions(dossier.CURRENT)))
"""
    assert deployed_python(installed_package, script) == dossier.instructions(dossier.CURRENT)


@pytest.mark.parametrize("format", ["solo", "dialogue"])
def test_current_ids_hash_actual_bodies_and_planning_format_is_explicit(format):
    assembled = {stage: prompts.load_role(stage, format) for stage in STAGES}
    other = {stage: prompts.load_role(stage, "dialogue" if format == "solo" else "solo") for stage in STAGES}
    for stage in ("plan", "plan-review", "plan-revise"):
        assert assembled[stage] == other[stage]
    assert assembled["draft"] != other["draft"]
    for prompt in assembled.values():
        assert prompt.version == "whole-episode-a/sha256:" + hashlib.sha256(prompt.body.encode()).hexdigest()
        assert "{{include:" not in prompt.body


@pytest.mark.parametrize(
    "component", ["common", "solo", "dialogue", "planner", "plan-revision", "plan-editor"]
)
def test_installed_planning_content_ids_follow_actual_components(installed_package, component):
    before = deployed_python(installed_package, SNAPSHOT)
    path = installed_package / "podgen/writing/prompts/current" / (component + ".md")
    original = path.read_bytes()
    try:
        path.write_bytes(
            original.replace(b"{{endsection}}", b"\nSYNTHETIC dependency edit.\r\n{{endsection}}")
            if component == "planner"
            else original + b"\nSYNTHETIC dependency edit.\r\n"
        )
        after = deployed_python(installed_package, SNAPSHOT)
        expected = set()
        for key in before:
            stage, format = key.split("/")
            dependencies = (
                {"planner"}
                if stage == "plan"
                else {"planner", "plan-revision"}
                if stage == "plan-revise"
                else {"plan-editor"}
                if stage == "plan-review"
                else {"common", format, "author"}
            )
            if component in dependencies:
                expected.add(key)
        assert {key for key in before if before[key] != after[key]} == expected
        assert {key for key in before if before[key]["version"] != after[key]["version"]} == expected
    finally:
        path.write_bytes(original)
