"""Shared export source turn usage test inputs and helpers."""

import json
from contextlib import nullcontext
from types import SimpleNamespace
from uuid import uuid4

from podgen.runtime.editorial import model_turns
from podgen.runtime.evaluation import export as exporting
from podgen.runtime.evaluation import export_archive
from podgen.runtime.evaluation.export import export_run


def export_saved(journal, directory, monkeypatch):
    """The exporter and charged_rows are real; adapt only persistence/archive paging."""
    manifest_id = uuid4()
    materials = journal.blob(b'{"exact":"saved material bytes"}').model_dump(mode="json")
    journal.snapshot.update(
        command=dict(
            run_id=str(journal.root["run_id"]),
            case_id="source-usage",
            limits=dict(max_total_input_tokens=1000000, max_elapsed_seconds=3600),
        ),
        materials_blob=materials,
        stages=[journal.root["stage"]],
    )
    journal.run = lambda run: dict(status="needs_attention", failure_code=None, manifest_id=manifest_id)
    journal.authorize_many = lambda refs: None
    monkeypatch.setattr(exporting, "WritingJournal", lambda *args: journal)
    monkeypatch.setattr(
        "podgen.runtime.evaluation.export_selection.ExecutionArchiveAdapter",
        lambda repo, project, *, prefetch_bytes: journal,
    )
    monkeypatch.setattr(
        "podgen.runtime.editorial.elapsed_budget.ElapsedBudget.load",
        lambda *args: SimpleNamespace(authorizations=()),
    )
    monkeypatch.setattr(
        "podgen.runtime.editorial.total_input_recovery.effective_ceiling", lambda *args, **kwargs: 1000000
    )
    # These cases have no editorial file graph; source accounting retains its actual manifest.
    monkeypatch.setattr(
        "podgen.runtime.evaluation.editorial_input_export.export_inputs", lambda *args, **kwargs: None
    )
    monkeypatch.setattr("podgen.runtime.editorial.finalization.read_finalization", lambda *args: None)
    monkeypatch.setattr(
        exporting,
        "snapshot",
        lambda j, run, roots, **kwargs: nullcontext({r["invocation_id"]: None for r in roots}),
    )
    monkeypatch.setattr("podgen.runtime.evaluation.export_selection.authorize_attempts", lambda *args: None)
    monkeypatch.setattr(export_archive, "event_pages", lambda j, root: iter([j.events(root)]))
    monkeypatch.setattr(
        export_archive, "turn_pages", lambda j, root, selection: iter([model_turns.rows(j, root)])
    )
    result = export_run(journal.repo, journal.project, journal.root["run_id"], directory)
    assert json.loads((directory / "run.json").read_text()) == result
    assert (directory / "inputs.json").read_bytes() == b'{"exact":"saved material bytes"}'
    return result
