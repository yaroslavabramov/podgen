"""Every journalled attempt of a line, in order, for the run archive."""

from podgen.research.hosted.contracts import ResearchConfig

from .engine import MAX_FAILED_ATTEMPTS, _key

PARTS = ("request", "response", "failure")


def turns(journal):
    profile = ResearchConfig.model_validate(journal.get("manifest")["config"]).profile
    for index in range(1, profile.max_passes + 1):
        for turn in range(profile.max_turns_per_pass + 1):
            # One bounded batch per turn: every attempt slot and the turn's tool results.
            keys = [
                _key(index, turn, part, attempt)
                for attempt in range(MAX_FAILED_ATTEMPTS + 1)
                for part in PARTS
            ]
            keys.extend(_key(index, turn, part) for part in ("tools", "check"))
            saved = journal.get_many(keys)
            if not saved:
                if turn == 0:
                    return
                break
            yield from ((key, saved[key]) for key in keys if key in saved)
