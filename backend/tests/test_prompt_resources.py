"""One editable component changes only its dependants, including in an installed wheel."""

import hashlib

import pytest

from podgen.writing import prompts
from podgen.writing.prompts import composition
from tests.support.prompt_resources import deployed_python
from tests.support.prompt_resources import installed_package as installed_package


def test_installed_research_brief_matches_source(installed_package):
    from podgen.episodes.production import dossier

    deployed = deployed_python(
        installed_package,
        """
import json
from podgen.episodes.production import dossier
print(json.dumps([dossier.instructions(dossier.CURRENT)]))
""",
    )
    assert deployed[0] == dossier.instructions(dossier.CURRENT)


def test_spoken_guidance_reaches_the_intended_roles(installed_package):
    script = """
import json
from podgen.writing.behavior import resolve_behavior
from podgen.writing.prompts import composition

profile = resolve_behavior()
detail = composition.read("spoken-detail.md").strip()
attribution = composition.render("author.md#attribution").strip()
assert detail and attribution
roles = ("draft", "dual-revise", "reader-review", "revision-verification",
         "fact-review", "fact-verification", "plan", "plan-review")
results = []
for fmt in ("solo", "dialogue"):
    for sources in ("cards", "research"):
        bodies = {role: profile.instructions(role, fmt, sources=sources).body for role in roles}
        judgment = composition.render("listener-review.md#judgment", format=fmt, sources=sources).strip()
        assert "`preserve`" in judgment and "`requested_change`" in judgment
        for role, text in bodies.items():
            assert text.count(judgment) == int(role in ("reader-review", "revision-verification"))
        results.append([[role for role, text in bodies.items() if guidance in text]
                        for guidance in (detail, attribution)])
print(json.dumps(results))
"""
    for detail_roles, attribution_roles in deployed_python(installed_package, script):
        assert detail_roles == ["draft", "dual-revise", "reader-review", "revision-verification"]
        assert attribution_roles == ["draft", "dual-revise"]


SNAPSHOT = """
import hashlib, json
from podgen.writing.prompts import load_anchor_repair_instructions, load_instruction_set, role_instructions
active = {}
for format in ("solo", "dialogue"):
    for stage, prompt in load_instruction_set(format).items():
        assert role_instructions(stage, format) == prompt.body
        active[stage + "/" + format] = dict(version=prompt.version, body=prompt.body)
repair = load_anchor_repair_instructions()
print(json.dumps(dict(active=active, repair=dict(version=repair.version, body=repair.body))))
"""


@pytest.mark.parametrize(
    "component", ["common", "solo", "dialogue", "author", "script-editor", "script-revision", "anchor-repair"]
)
def test_edit_one_installed_component_changes_only_applicable_bodies(installed_package, component):
    target = installed_package
    before = deployed_python(target, SNAPSHOT)
    path = target / "podgen/writing/prompts/current" / f"{component}.md"
    original = path.read_bytes()
    try:
        # A real single-file edit, including exact CRLF bytes; no generated files or registration.
        path.write_bytes(original + b"\nSYNTHETIC component edit.\r\n")
        after = deployed_python(target, SNAPSHOT)
        assert (after["repair"] != before["repair"]) == (component == "anchor-repair")
        for key, old in before["active"].items():
            stage, format = key.split("/")
            affected = component in (
                "common",
                {"draft": "author", "review": "script-editor", "revise": "script-revision"}[stage],
                format,
            )
            assert (after["active"][key]["version"] != old["version"]) == affected
            assert (after["active"][key]["body"] != old["body"]) == affected
            if affected:
                assert "SYNTHETIC component edit.\r\n" in after["active"][key]["body"]
    finally:
        path.write_bytes(original)
    assert deployed_python(target, SNAPSHOT) == before


def test_content_id_hashes_actual_bytes_and_includes_are_explicit(monkeypatch, tmp_path):
    root = tmp_path / "current"
    root.mkdir()
    (root / "common.md").write_bytes(b"same\r\n")
    (root / "script-editor.md").write_bytes(b"{{include:common.md}}\nbody")
    monkeypatch.setattr(composition, "files", lambda _: tmp_path)
    prompt = prompts.load_role("review", "solo")
    assert prompt.body == "same\r\n\nbody"
    assert prompt.version == "whole-episode-a/sha256:" + hashlib.sha256(prompt.body.encode()).hexdigest()
    (root / "common.md").write_bytes(b"edited\n")
    assert prompts.load_role("review", "solo") != prompt
    (root / "common.md").write_text("{{include:script-editor.md}}")
    with pytest.raises(Exception, match="cyclic_writing_prompt_include"):
        prompts.load_role("review", "solo")


@pytest.mark.parametrize("stage", ["plan", "plan-review", "plan-revise"])
@pytest.mark.parametrize("format", ["solo", "dialogue"])
def test_planning_current_public_api_matches_run_assembly(stage, format):
    assembled = prompts.load_instruction_set(format, include_planning=True)
    assert prompts.role_instructions(stage, format) == assembled[stage].body


def test_edit_installed_plan_review_only_changes_plan_review_in_both_formats(installed_package):
    script = """
import json
from podgen.writing.prompts import load_instruction_set
print(json.dumps({stage+'/'+format:dict(version=p.version,body=p.body)
for format in ('solo','dialogue') for stage,p in load_instruction_set(format,include_planning=True).items()}))
"""
    before = deployed_python(installed_package, script)
    path = installed_package / "podgen/writing/prompts/current/plan-editor.md"
    original = path.read_bytes()
    try:
        path.write_bytes(original + b"\nSYNTHETIC revised plan editor guidance.\n")
        after = deployed_python(installed_package, script)
        assert {key for key in before if before[key] != after[key]} == {
            "plan-review/solo",
            "plan-review/dialogue",
        }
    finally:
        path.write_bytes(original)
