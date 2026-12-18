"""Compile the selected show before admission. Only the worker prepares hosted research bytes."""

from dataclasses import dataclass

from podgen.domain.canonical import digest
from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.episodes.production.contracts import ProductionConfig
from podgen.episodes.production.journal import ProductionJournal
from podgen.episodes.production.prepare import validate_configuration
from podgen.persistence.database import one

from .casting.compilation import compile_production
from .contracts import EpisodeInput
from .limits import validate_offer


@dataclass(frozen=True)
class Prepared:
    body: EpisodeInput
    request_hash: str
    config: ProductionConfig

    def save(self, tx, store):
        row = ProductionJournal(store.repo, store.project, self.body.run_id).prepare(self.config, tx=tx)
        params = dict(
            p=store.project,
            r=self.body.run_id,
            a=store.repo.actor_id,
            s=self.body.show_id,
            v=self.body.show_revision,
            account=store.initiator_id,
            request=self.request_hash,
        )
        inserted = one(
            tx,
            """INSERT INTO web_episodes
            (project_id,run_id,actor_id,show_id,show_revision,initiator_id,request_hash)
            VALUES(:p,:r,:a,:s,:v,:account,:request) ON CONFLICT DO NOTHING RETURNING 1""",
            **params,
        )
        if not inserted and not one(
            tx,
            """SELECT 1 FROM web_episodes WHERE project_id=:p AND run_id=:r
            AND actor_id=:a AND show_id=:s AND show_revision=:v
            AND initiator_id IS NOT DISTINCT FROM CAST(:account AS uuid)
            AND (request_hash IS NULL OR request_hash=:request)""",
            **params,
        ):
            raise Conflict("episode_membership_changed")
        return row


def _limits(store, preset, body, state, policy):
    if store.hosted and state["configuration_hash"]:
        # Starting a prepared assignment preserves its settings, even if the
        # duration offer changed between preparation and execution.
        return state["writing_limit"], state["research_limit"]
    research = body.max_research_jobs
    writing = body.writing_max_cost_usd
    limit = preset.research_limit(body.minutes, policy=policy)
    if not state["configuration_hash"] and research is not None and research > limit:
        raise ContractError("episode_research_limit_unavailable")
    if store.hosted:
        if writing is not None:
            raise ContractError("episode_budget_unavailable")
        if not limit or body.minutes > preset.max_minutes(policy):
            raise ContractError("episode_limits_unavailable")
        research = research or limit
        writing = (preset.long_offer(body.minutes) or preset.config.settings).writing_max_cost_usd
    return writing, research


def prepare(store, config, body, *, start_id=None):
    """No SQL connection or authorization snapshot spans profile or object reads."""
    request_hash = digest(body.model_dump(mode="json"))
    with store.repo.database.read_transaction() as tx:
        store.authorize(tx, write=True)
        state = one(
            tx,
            """SELECT v.payload,r.configuration_hash,r.actor_id,
                    CASE WHEN e.request_hash = :request AND r.actor_id = :actor AND c.request_hash IS NULL
                         THEN r.configuration END AS prepared_config,
                    r.configuration->'hosts'->>'show_title' AS title,
                    r.configuration->'settings'->>'writing_max_cost_usd' AS writing_limit,
                    (r.configuration->'settings'->>'max_research_jobs')::int AS research_limit,
                    e.request_hash, e.initiator_id, c.request_hash AS admitted
                FROM web_show_revisions v JOIN web_shows s USING(project_id,show_id)
                LEFT JOIN episode_production_runs r ON r.project_id=s.project_id AND r.run_id=:run
                LEFT JOIN web_episodes e ON e.project_id=s.project_id AND e.run_id=:run
                LEFT JOIN web_commands c ON c.project_id=s.project_id AND c.command_id=CAST(:command AS uuid)
                WHERE s.project_id=:p AND s.actor_id=:actor AND s.show_id=:show AND v.revision=:v""",
            p=store.project,
            actor=store.repo.actor_id,
            request=request_hash,
            run=body.run_id,
            show=body.show_id,
            v=body.show_revision,
            command=start_id,
        )
    if not state:
        raise AccessDenied()
    if state["request_hash"] and (
        state["request_hash"] != request_hash or state["initiator_id"] != store.initiator_id
    ):
        raise Conflict("episode_run_configuration_changed")
    if state["admitted"] or (store.hosted and not start_id and state["request_hash"]):
        # A hosted preparation is already complete. A start must still pass the
        # admission replay check for its actor, grant and request.
        return None
    previous = state["configuration_hash"]
    show = state["payload"]
    if previous:
        if state["actor_id"] != store.repo.actor_id:
            raise Conflict("episode_run_configuration_changed")
        if state["title"] is None:
            show = {key: value for key, value in show.items() if key != "name"}
    preset = config.preset(show["preset_id"], show["preset_hash"])
    if state["prepared_config"] is not None:
        # An identical, authorized request already has a cast and limits. Starting
        # it after a release must not reinterpret the original storyteller choice.
        production = ProductionConfig.model_validate(state["prepared_config"])
        validate_configuration(store.repo, store.project, production)
        return Prepared(body, request_hash, production)
    writing, research = _limits(store, preset, body, state, config.limits)
    production = compile_production(
        preset,
        show,
        storyteller_id=body.storyteller_id,
        run_id=body.run_id,
        topic=body.topic,
        minutes=body.minutes,
        cutoff=body.knowledge_cutoff.isoformat(),
        writing_max_cost_usd=writing,
        max_research_jobs=research,
    )
    if previous and previous != digest(production.model_dump(mode="json")):
        raise Conflict("episode_run_configuration_changed")
    if store.hosted and not previous:
        validate_offer(preset, production)
    validate_configuration(store.repo, store.project, production)
    return Prepared(body, request_hash, production)
