"""Provision a web installation from an existing authorized episode without a provider call."""

import argparse
import json
import os
from pathlib import Path
from uuid import UUID

from podgen.episodes.production.contracts import AudioVerification, ProductionConfig
from podgen.episodes.production.journal import ProductionJournal
from podgen.persistence.database import Database
from podgen.persistence.objects import FileObjectStore
from podgen.persistence.repository import Repository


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
        repo = Repository(
            db, FileObjectStore(Path(state["objects"])), UUID(state["actor"]), purpose="evaluation"
        )
        project = UUID(state["project"])
        saved = ProductionJournal(repo, project, args.episode_run).read()
        config = ProductionConfig.model_validate(saved["configuration"])
        if config.settings.audio_verification is None:
            from podgen.episode_cli import DEFAULT_AUDIO_VERIFICATION

            config = config.model_copy(
                update={
                    "settings": config.settings.model_copy(
                        update={
                            "audio_verification": AudioVerification.model_validate(DEFAULT_AUDIO_VERIFICATION)
                        }
                    )
                }
            )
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
