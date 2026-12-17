"""Show seed provenance, global revision numbering and cumulative usage without inventing paid calls."""

from pathlib import Path

from podgen.runtime.editorial.editorial_continuation.budget import own_usage, split_usage
from podgen.runtime.editorial.editorial_continuation.source import KEY, offset, seed


def export(journal, run_id, manifest, write_json):
    binding = manifest[KEY]
    script, _, readings, _ = seed(journal, manifest)
    write_json(Path("editorial-continuation.json"), binding)
    write_json(Path("editorial-seed-script.json"), script)
    write_json(Path("editorial-seed-readings.json"), readings)
    charged = own_usage(journal, run_id)
    total = {key: binding["inherited_usage"][key] + charged[key] for key in charged}
    revisions = 0
    for stage in manifest["stages"]:
        if not stage.startswith("revise-"):
            continue
        row = journal.invocation(run_id, stage)
        if row is None or row["status"] != "completed":
            continue
        if manifest["command"].get("editorial_terminal_cut") and journal.output(row)["revision"][
            "application"
        ].get("decline_reason"):
            continue
        revisions += 1
    return dict(
        editorial_continuation=binding,
        usage_ledger=split_usage(manifest, total),
        revisions_completed=offset(manifest) + revisions,
        max_total_revisions=binding["max_total_revisions"],
    )
