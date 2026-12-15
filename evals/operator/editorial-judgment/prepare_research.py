"""Render matched provider inputs from a saved assignment, without submitting any jobs."""

import argparse
import json
from pathlib import Path

from podgen.episodes.production import dossier
from podgen.research.hosted.brief import brief, model_payload
from podgen.research.hosted.contracts import ResearchConfig


def requests(config):
    goal, strategy, report = dossier.instructions(dossier.CURRENT).split("\n\n## ")
    valyu = {
        "query": brief(goal, model_payload(config.assignment)),
        "research_strategy": "## " + strategy,
        "report_format": "## " + report,
    }
    return {"exa": {"query": "\n\n".join(valyu.values())}, "valyu": valyu}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    config = ResearchConfig.model_validate(
        json.loads(args.manifest.read_text())["config"]
    )
    print(json.dumps(requests(config), ensure_ascii=False, indent=2))
