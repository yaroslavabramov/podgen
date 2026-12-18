"""Provision a web installation from an existing authorized episode without a provider call."""

import argparse
import json
import os
from pathlib import Path
from uuid import UUID

from podgen.domain.contracts.common import RuntimeRef
from podgen.episodes.production import duration_reference
from podgen.episodes.production.contracts import ProductionConfig
from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.database import Database
from podgen.persistence.objects import FileObjectStore
from podgen.persistence.repository import Repository


def preset_from_episode(repo, project, saved):
    """The selected solo recording can calibrate its own preset, including a new voice."""
    config = ProductionConfig.model_validate(saved["configuration"])
    raw = config.model_dump(mode="json")
    settings = raw["settings"]
    if config.settings.audio_verification is None:
        from podgen.episode_cli import DEFAULT_AUDIO_VERIFICATION

        settings["audio_verification"] = DEFAULT_AUDIO_VERIFICATION
    if config.format == "solo" and saved["status"] in ("assembled", "accepted"):
        ref = RuntimeRef.model_validate(saved["progress"]["assembly_ref"])
        measurement = duration_reference.resolve(repo, project, ref, config.settings.audio_profile.synthesis)
        settings["duration_reference"] = measurement.model_dump(mode="json")
    return ProductionConfig.model_validate(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference-state", type=Path, required=True)
    parser.add_argument("--episode-run", type=UUID, required=True)
    parser.add_argument("--name", default="Existing production configuration")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    state = json.loads(args.reference_state.read_text())
    db = Database(state["database_url"])
    try:
        repo = Repository(db, FileObjectStore(Path(state["objects"])), UUID(state["actor"]))
        project = UUID(state["project"])
        saved = ProductionJournal(repo, project, args.episode_run).read()
        config = preset_from_episode(repo, project, saved)
        installation = dict(
            database_url=state["database_url"],
            project=str(project),
            actor=state["actor"],
            objects=str(Path(state["objects"]).resolve()),
            presets=[dict(id="default", name=args.name, configuration=config.model_dump(mode="json"))],
        )
        args.out.parent.mkdir(parents=True, exist_ok=True)
        # Never overwrite an existing installation (which can include other configured presets).
        fd = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as stream:
            json.dump(installation, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        print(f"Installation configuration written to {args.out}. No generation started.")
    finally:
        db.engine.dispose()


if __name__ == "__main__":
    main()
