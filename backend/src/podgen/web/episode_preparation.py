"""Compile the selected show before admission. Only the worker prepares hosted research bytes."""

from dataclasses import dataclass

from podgen.domain.canonical import digest
from podgen.domain.errors import AccessDenied, Conflict, ContractError
from podgen.episodes.production.contracts import ProductionConfig
from podgen.episodes.production.journal import ProductionJournal
from podgen.episodes.production.prepare import validate_configuration
from podgen.episodes.production.progress import initial_checkpoint
from podgen.persistence.database import one

from .casting.compilation import compile_production, normalize
from .contracts import EpisodeInput
from .funding import validate_offer
from .profiles import Preset


@dataclass(frozen=True)
class Prepared:
    body: EpisodeInput
    request_hash: str
    preset: Preset
    config: ProductionConfig

    def preview(self, tx, store):
        existing = one(
            tx,
            """SELECT * FROM episode_production_runs
            WHERE project_id=:p AND run_id=:r FOR UPDATE""",
            p=store.project,
            r=self.body.run_id,
        )
        if existing:
            if existing["actor_id"] != store.repo.actor_id or (
                existing["configuration_hash"] != digest(self.config.model_dump(mode="json"))
            ):
                raise Conflict("episode_run_configuration_changed")
            return existing
        return dict(
            run_id=self.body.run_id,
            configuration=self.config.model_dump(mode="json"),
            revision=0,
            progress=initial_checkpoint(self.config),
            status="prepared",
            phase="research",
            desired_state="running",
        )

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


def _with_storyteller(preset, show, identity):
    if identity is None:
        return show
    cast = normalize(preset, show.get("cast"))
    if len(cast.hosts) != 2 or identity not in {h.id for h in cast.hosts}:
        raise ContractError("episode_storyteller_unavailable")
    value = cast.model_dump(mode="json")
    for host in value["hosts"]:
        host["role"] = "teller" if host["id"] == identity else "listener"
    return dict(show, cast=value)


def prepare(store, config, body, *, start_id=None):
    """No SQL connection or authorization snapshot spans profile or object reads."""
    request_hash = digest(body.model_dump(mode="json"))
    with store.repo.database.read_transaction() as tx:
        store.authorize(tx, write=True, spend=start_id is not None)
        state = one(
            tx,
            """SELECT v.payload,r.configuration_hash,r.actor_id,
                    r.configuration->'hosts'->>'show_title' AS title,
                    e.request_hash, e.initiator_id, c.request_hash AS admitted
                FROM web_show_revisions v JOIN web_shows s USING(project_id,show_id)
                LEFT JOIN episode_production_runs r ON r.project_id=s.project_id AND r.run_id=:run
                LEFT JOIN web_episodes e ON e.project_id=s.project_id AND e.run_id=:run
                LEFT JOIN web_commands c ON c.project_id=s.project_id AND c.command_id=CAST(:command AS uuid)
                WHERE s.project_id=:p AND s.actor_id=:actor AND s.show_id=:show AND v.revision=:v""",
            p=store.project,
            actor=store.repo.actor_id,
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
        # admission replay check for its actor, grant, request and price.
        return None
    previous = state["configuration_hash"]
    show = state["payload"]
    if previous:
        if state["actor_id"] != store.repo.actor_id:
            raise Conflict("episode_run_configuration_changed")
        if state["title"] is None:
            show = {key: value for key, value in show.items() if key != "name"}
    preset = config.preset(show["preset_id"], show["preset_hash"])
    if (
        not previous
        and body.max_research_jobs is not None
        and body.max_research_jobs > preset.research_limit(body.minutes)
    ):
        raise ContractError("episode_research_limit_unavailable")
    production = compile_production(
        preset,
        _with_storyteller(preset, show, body.storyteller_id),
        run_id=body.run_id,
        topic=body.topic,
        minutes=body.minutes,
        cutoff=body.knowledge_cutoff.isoformat(),
        writing_max_cost_usd=body.writing_max_cost_usd,
        max_research_jobs=body.max_research_jobs,
    )
    if previous and previous != digest(production.model_dump(mode="json")):
        raise Conflict("episode_run_configuration_changed")
    if store.hosted and not previous:
        validate_offer(preset, production)
    validate_configuration(store.repo, store.project, production)
    return Prepared(body, request_hash, preset, production)
