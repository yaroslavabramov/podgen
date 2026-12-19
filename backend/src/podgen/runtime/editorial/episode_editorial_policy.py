"""The normal episode spends two ordinary passes and one conditional local edit."""

from podgen.writing.revision.assignment import required

POLICY_VERSION = "episode-editorial/1"
KEY = "episode_editorial_policy"
INITIAL_COST_KEY = "initial_writing_cost_usd"
ORDINARY_PASSES = 2
LOCAL_REPAIR_EXHAUSTED = "episode_final_local_repair_exhausted"
LOCAL_REPAIR_REQUIRES_MATERIAL = "episode_final_local_repair_requires_material"


def repair_round(command):
    if command.get(KEY) == POLICY_VERSION:
        return command["max_script_revisions"] + 1
    return None


def may_rewrite(command, index, readings, *, short):
    return index < command["max_script_revisions"] or (
        not short and repair_round(command) == index + 1 and _has_local_work(readings)
    )


def _has_local_work(readings):
    """Admit a repair only if all required work is addressed and has local scope."""
    has_work = False
    for review in readings.values():
        findings = [finding for finding in review["findings"] if required(finding)]
        if not findings:
            continue
        if review["revision_scope"]["scale"] != "local" or any(not f["anchors"] for f in findings):
            return False
        has_work = True
    return has_work
