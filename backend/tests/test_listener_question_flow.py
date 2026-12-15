"""Real GPS/Snow inputs, cached texts only, and a one-field question correction through ordinary CLI."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from podgen import writing_cli
from podgen.writing.plan_views import candidate_view
from podgen.writing.projection_versions import CURRENT
from tests import FIXTURES
from tests.support.editorial_independence import invoke, payload, prepare
from tests.support.listener_question_flow import QuestionFlowProvider, current_planner_reply
from tests.support.own_plan import own_dataset as own_dataset

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "case,question",
    [
        ("gps-clock", "Зачем навигатору измерять время, чтобы найти место?"),
        ("snow-pump", "Как оценить пользу решения, если улучшение началось до него?"),
        ("snow-pump", None),
    ],
)
def test_accepted_listener_question_reaches_author_and_review_without_replacing_brief(
    own_dataset, case, question, tmp_path, monkeypatch
):
    prefix, _, own, _, _ = prepare(own_dataset, case, tmp_path, monkeypatch)
    if case == "gps-clock":
        folder = FIXTURES / "role-projection/gps"
        initial = json.loads((folder / "accepted-plan.json").read_text())
        draft = json.loads((folder / "draft.json").read_text())
    else:
        initial = json.loads((ROOT / f"evals/editorial-inputs/v1/{case}/fixed-plan.json").read_text())["plan"]
        draft = json.loads((FIXTURES / "scripts/snow-draft.json").read_text())
    before = json.dumps(initial, ensure_ascii=False)
    proposed = current_planner_reply(initial)
    provider = QuestionFlowProvider(proposed, draft, question)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(writing_cli, "OpenAIProvider", lambda *args, **kwargs: provider)
    assert invoke(prefix, "run", **own) == 0
    views = {body["metadata"]["podgen_stage"]: payload(body) for body in provider.requests}
    assignment = json.loads((tmp_path / "shared.json").read_text())["assignment"]
    for view in views.values():
        assert view["assignment"]["question"] == assignment["question"]
        assert view["assignment"]["audience"] == assignment["audience"]
    central = provider.accepted["plan"]["main_question"]
    assert views["draft"]["story"]["main_question"] == central
    opening = initial["plan"]["opening"]
    refs = {key: f"M{index}" for index, key in enumerate(views["plan"]["material_catalog"], 1)}
    assert views["draft"]["story"]["opening"] == {
        "approach": opening["approach"],
        "question_to_open": opening["question_to_open"],
        "support_refs": [refs[key] for key in opening["material_refs"]],
    }
    assert views["review"]["editorial_frame"]["main_question"] == central
    assert views["review"]["draft"]["utterances"][0]["text"] == draft["utterances"][0]["text"]
    assert views["plan-review"]["candidate_plan"] == proposed
    assert all(v["assignment"]["audience"] == assignment["audience"] for v in views.values())
    if question is not None:
        assert views["plan-revise"]["revision_guidance"]["findings"][0]["requested_change"] == question
        assert views["plan-review-revised"]["candidate_plan"] == candidate_view(
            provider.accepted, projection_version=CURRENT
        )
        restored = deepcopy(provider.accepted)
        restored["plan"]["main_question"] = initial["plan"]["main_question"]
        assert restored == proposed
    else:
        assert central == assignment["question"]  # Still explicit when the accepted wording is unchanged.
    if case == "gps-clock":
        assert (
            len({central, assignment["question"], views["draft"]["story"]["opening"]["question_to_open"]})
            == 3
        )
    assert json.loads((tmp_path / "export/final.json").read_text())["output"] == draft
    assert json.dumps(initial, ensure_ascii=False) == before
