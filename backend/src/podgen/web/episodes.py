"""Episode preparation pins an immutable show revision without duplicating the coordinator."""

from podgen.domain.canonical import digest
from podgen.domain.errors import AccessDenied, Conflict
from podgen.episodes.production.prepare import prepare
from podgen.persistence.database import one, query


def create(store, config, body):
    repo, project = store.repo, store.project
    with repo.database.read_transaction() as tx:
        store.show(body.show_id, tx)
        show = one(
            tx,
            """SELECT payload FROM web_show_revisions
          WHERE project_id=:p AND show_id=:s AND revision=:v""",
            p=project,
            s=body.show_id,
            v=body.show_revision,
        )
        if show is None:
            raise AccessDenied()
        show = show["payload"]
    preset = config.preset(show["preset_id"], show["preset_hash"])
    raw = preset.config.model_dump(mode="json")
    seconds = body.minutes * 60
    raw.update(
        run_id=str(body.run_id),
        topic=body.topic,
        audience=show["audience"],
        knowledge_cutoff=body.knowledge_cutoff.isoformat(),
        min_seconds=int(seconds * 0.9),
        target_seconds=seconds,
        max_seconds=int(seconds * 1.1),
    )
    production = preset.config.model_validate(raw)
    # Same run ID and complete input replays the existing preparation, including after response loss.
    with repo.database.read_transaction() as tx:
        store.authorize(tx)
        previous = one(
            tx,
            """SELECT configuration_hash,actor_id FROM episode_production_runs
                       WHERE project_id=:p AND run_id=:r""",
            p=project,
            r=body.run_id,
        )
    if previous:
        if previous["actor_id"] != repo.actor_id or previous["configuration_hash"] != digest(raw):
            raise Conflict("episode_run_configuration_changed")
    # Replay the complete provider-free preparation: a prior failure may have
    # saved the parent but not yet prepared its deterministic research child.
    prepare(repo, project, production)
    with repo.database.transaction() as tx:
        store.authorize(tx, write=True)
        query(
            tx,
            """INSERT INTO web_episodes(project_id,run_id,actor_id,show_id,show_revision)
          VALUES(:p,:r,:a,:s,:v) ON CONFLICT DO NOTHING""",
            p=project,
            r=body.run_id,
            a=repo.actor_id,
            s=body.show_id,
            v=body.show_revision,
        )
        saved = one(
            tx, "SELECT * FROM web_episodes WHERE project_id=:p AND run_id=:r", p=project, r=body.run_id
        )
        if (saved["actor_id"], saved["show_id"], saved["show_revision"]) != (
            repo.actor_id,
            body.show_id,
            body.show_revision,
        ):
            raise Conflict("episode_membership_changed")
    return store.episode_rows(identity=body.run_id)[0]
