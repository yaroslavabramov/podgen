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
from podgen.writing import behavior as current_behavior
from podgen.writing.prompts import composition

profile = current_behavior
detail = composition.read("spoken-detail.md").strip()
solo_detail = composition.render("solo/spoken-detail.md").strip()
attribution = composition.render("author.md#attribution").strip()
disagreement = composition.render("author.md#disagreement").strip()
conversation = composition.read("listener-dialogue.md").strip()
claim_tests = {fmt: composition.render("fact-review.md#claims", format=fmt).strip()
               for fmt in ("solo", "dialogue")}
assert detail and attribution and disagreement and conversation and all(claim_tests.values())
assert claim_tests["solo"] != claim_tests["dialogue"]
roles = ("draft", "dual-revise", "reader-review", "revision-verification",
         "fact-review", "fact-verification", "plan", "plan-review")
results = []
for fmt in ("solo", "dialogue"):
    bodies = {role: profile.instructions(role, fmt).body for role in roles}
    judgment = composition.render(f"{fmt}/listener-review.md#judgment", format=fmt).strip()
    assert judgment and solo_detail
    for role, text in bodies.items():
        listener = role in ("reader-review", "revision-verification")
        assert text.count(disagreement) == int(listener or role in ("draft", "dual-revise"))
        assert text.count(judgment) == int(listener)
        assert text.count(solo_detail) == int(fmt == "solo" and (listener or role == "dual-revise"))
        assert text.count(conversation) == int(role == "reader-review" and fmt == "dialogue")
        for target, claim_test in claim_tests.items():
            assert text.count(claim_test) == int(fmt == target and role in ("fact-review", "fact-verification"))
    results.append([[role for role, text in bodies.items() if guidance in text]
                    for guidance in (detail, attribution)])
print(json.dumps(results))
"""
    solo, dialogue = deployed_python(installed_package, script)
    assert solo == [["draft"], ["draft"]]
    assert dialogue == [
        ["draft", "dual-revise", "reader-review", "revision-verification"],
        ["draft", "dual-revise"],
    ]


SNAPSHOT = """
import json
from podgen.writing.prompts import load_role
active = {}
for format in ("solo", "dialogue"):
    prompt = load_role("draft", format)
    active["draft/" + format] = dict(version=prompt.version, body=prompt.body)
repair = load_role("anchor-repair")
print(json.dumps(dict(active=active, repair=dict(version=repair.version, body=repair.body))))
"""


@pytest.mark.parametrize("component", ["common", "solo", "dialogue", "author", "anchor-repair"])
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
            affected = component in ("common", "author", key.split("/")[1])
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
    (root / "author.md").write_bytes(b"{{include:common.md}}\nbody")
    monkeypatch.setattr(composition, "files", lambda _: tmp_path)
    prompt = prompts.load_role("draft", "solo")
    assert prompt.body == "same\r\n\nbody"
    assert prompt.version == "whole-episode-a/sha256:" + hashlib.sha256(prompt.body.encode()).hexdigest()
    (root / "common.md").write_bytes(b"edited\n")
    assert prompts.load_role("draft", "solo") != prompt
    (root / "common.md").write_text("{{include:author.md}}")
    with pytest.raises(Exception, match="cyclic_writing_prompt_include"):
        prompts.load_role("draft", "solo")


def test_edit_installed_plan_review_only_changes_plan_review_in_both_formats(installed_package):
    script = """
import json
from podgen.writing.prompts import load_role
print(json.dumps({stage+'/'+format:dict(version=p.version,body=p.body)
for format in ('solo','dialogue') for stage in ('draft','plan','plan-review','plan-revise')
for p in [load_role(stage,format)]}))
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
