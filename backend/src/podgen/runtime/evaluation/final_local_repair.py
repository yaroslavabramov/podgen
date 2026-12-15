"""One bounded repair when the only remaining work is a missed local wording issue.

A reader can miss a local defect in early readings and report it later. When both readings of the
last allowed round leave nothing but such late, local findings, one editorial continuation repairs
them with the ordinary revision and rereadings. Anything new, introduced by revision or broader than
a local edit still stops the episode.
"""

from podgen.domain.contracts.common import RuntimeRef
from podgen.writing.revision.assignment import required

from .reading_outcome import read_outcome

LATE_REASONS = ("substantive_missed_issue",)


def eligible(journal, run_id):
    outcome = read_outcome(journal, run_id)
    if outcome is None or outcome["status"] != "revision_limit_exhausted":
        return False
    remaining = False
    for ref in outcome["reading_refs"].values():
        review = journal.read(RuntimeRef.model_validate(ref))["output"]
        needed = {index for index, finding in enumerate(review["findings"]) if required(finding)}
        if not needed:
            continue
        late = {
            entry["finding_index"]
            for entry in review.get("late_findings", [])
            if entry.get("reason_kind") in LATE_REASONS
        }
        if not needed <= late or review["revision_scope"]["scale"] != "local":
            return False
        remaining = True
    return remaining
