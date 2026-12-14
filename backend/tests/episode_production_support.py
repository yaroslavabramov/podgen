"""Real journals and services, with local research, source and audio transports."""

from uuid import uuid4

from podgen.episodes.production.contracts import ProductionConfig, ProductionSettings
from podgen.episodes.production.prepare import prepare
from podgen.episodes.production.service import EpisodeProduction
from podgen.persistence.database import query
from podgen.runtime.evaluation.episode_editorial_policy import INITIAL_COST_KEY, KEY
from podgen.runtime.evaluation.profiles import create_profile
from podgen.sources.acquisition import service
from tests.audio_cases import config as audio_config
from tests.audio_cases import response as audio_response
from tests.audio_cases import signal
from tests.hosted_research_support import Provider, response
from tests.research_material_provider import ResearchProvider
from tests.source_acquisition_support import Fetcher, setup

REPORT = (
    "# Report\n\n"
    + "Complete connected explanation. " * 50
    + "\n\n**Sources:**\n11. [Document](https://example.com/article)\n"
)


def prepare_archived_episode(repo, project, config):
    """Simulate a row first prepared before the native policy was pinned."""
    prepare(repo, project, config)
    with repo.database.transaction() as tx:
        query(
            tx,
            """UPDATE episode_production_runs SET progress = progress - :key - :cost_key - 'plan_editorial_policy'
               WHERE project_id=:p AND run_id=:r""",
            p=project,
            r=config.run_id,
            key=KEY,
            cost_key=INITIAL_COST_KEY,
        )
    # Repeating provider-free preparation must not upgrade the saved policy.
    assert KEY not in prepare(repo, project, config)["progress"]


class Speech:
    def __init__(self):
        self.calls = []

    def submit(self, request, credential):
        self.calls.append(request)
        return audio_response(request.provider, signal(seconds=3))


def setup_episode(repo, scope, producer, monkeypatch, *, hosts=None, models=None):
    request, _ = setup(repo, scope, producer)
    monkeypatch.setattr(service, "_check_ssrf", lambda url: None)
    from podgen.research.exa.client import Client
    from podgen.research.hosted.transport import Response

    monkeypatch.setenv("EXA_API_KEY", "fixture")
    monkeypatch.setattr("podgen.research.exa.pages._check_ssrf", lambda url: None)
    monkeypatch.setattr(
        Client, "contents", lambda self, body: Response(200, {}, b'{"results":[],"costDollars":{"total":0}}')
    )
    monkeypatch.setenv("TEST_RESEARCH_KEY", "fixture")
    monkeypatch.setenv("TEST_SYNTHESIS_KEY", "fixture")
    refs = {}
    for key, roles in (
        ("writer", ["writer"]),
        ("reviewer", ["editorial_reviewer", "plan_reviewer"]),
        ("planner", ["planner"]),
    ):
        refs[key] = create_profile(
            repo,
            scope[0],
            model={"writer": "claude-opus-5-5", "reviewer": "gpt-6.1-terra", "planner": "gpt-6.1-sol"}[key],
            provider="anthropic" if key == "writer" else "openai",
            context_limit=200000,
            output_limit=24576,
            roles=roles,
            reasoning_effort="medium",
        ).ref
    candidate = audio_config().profiles[0]
    settings = ProductionSettings(
        research_instructions="Research the supplied assignment.",
        research_profile=dict(agent="deep-research-preview-04-2026", credential_env="TEST_RESEARCH_KEY"),
        acquisition=dict(profile_ref=request.profile_ref, rights=request.rights),
        writer_profile_ref=refs["writer"],
        reviewer_profile_ref=refs["reviewer"],
        planner_profile_ref=refs["planner"],
        plan_reviewer_profile_ref=refs["reviewer"],
        audio_profile=candidate,
        writing_limits=dict(
            max_total_input_tokens=196608, max_total_output_tokens=131072, max_elapsed_seconds=7200
        ),
        max_research_jobs=2,
        audio_max_cost_usd="5",
        accepts_variable_research_cost=True,
    )
    config = ProductionConfig(
        run_id=uuid4(),
        topic="Как расшифровали египетские иероглифы",
        settings=settings,
        **(dict(format="dialogue", hosts=hosts) if hosts is not None else {}),
    )
    fetcher = Fetcher()

    monkeypatch.setattr(service, "HttpSourceFetcher", lambda **kwargs: fetcher)

    hosted = Provider(
        response("completed", steps=[dict(type="model_output", content=[dict(type="text", text=REPORT)])])
    )
    models, speech = models or ResearchProvider(), Speech()
    runner = EpisodeProduction(
        repo,
        scope[0],
        config.run_id,
        research_provider=hosted,
        model_provider=lambda _: models,
        audio_transport=speech,
    )
    return config, runner, hosted, models, speech, fetcher


class ScriptRecognizer:
    """Hears exactly the episode's accepted script."""

    def __init__(self, repo, project, run_id):
        self.repo, self.project, self.run_id, self.calls = repo, project, run_id, []

    def submit(self, request, body, credential):
        import json
        from uuid import UUID

        from podgen.audio.http import HttpReceipt
        from podgen.episodes.production.journal import ProductionJournal
        from podgen.runtime.evaluation.journal import EvaluationJournal
        from podgen.runtime.evaluation.reading_validation import read_descriptor

        self.calls.append(request)
        writing = UUID(
            ProductionJournal(self.repo, self.project, self.run_id).read()["progress"]["writing_run_id"]
        )
        script = read_descriptor(EvaluationJournal(self.repo, self.project), writing).outcome["output"]
        words = " ".join(u["text"] for u in script["utterances"]).split()
        segments = [dict(text=w, start=i * 0.01, end=i * 0.01 + 0.008) for i, w in enumerate(words)]
        value = dict(
            text=" ".join(words), duration=len(words) * 0.01, segments=segments, request_id="fixture"
        )
        return HttpReceipt(200, {"content-type": "application/json"}, json.dumps(value).encode(), 20)
