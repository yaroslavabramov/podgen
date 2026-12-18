"""Export exact child artifacts and an assembled, acoustically unreviewed master."""

from pathlib import Path
from uuid import UUID

from podgen.domain.errors import ContractError
from podgen.persistence.export_files import export_files
from podgen.persistence.read_authorization import read_connection
from podgen.research.export import export as export_research
from podgen.research.hosted.journal import ResearchJournal
from podgen.runtime.editorial.episode_editorial_policy import ORDINARY_PASSES
from podgen.runtime.evaluation.audio.assembly.export import export_saved as export_assembly
from podgen.runtime.evaluation.export import export_run
from podgen.runtime.recording.export_directory import bind_directory, write_json
from podgen.runtime.recording.journal import AudioJournal

from .contracts import ProductionConfig
from .recognition import render_id


def status(row):
    progress = row["progress"]
    return dict(
        run_id=str(row["run_id"]),
        revision=row["revision"],
        topic=row["configuration"]["topic"],
        state=row["status"],
        phase=row["phase"],
        desired_state=row["desired_state"],
        research=progress.get("research_status"),
        writing_run_id=progress.get("writing_run_id"),
        revisions_used=progress.get("revisions_used", 0),
        max_script_revisions=ORDINARY_PASSES + 1,
        error_code=progress.get("error_code") if row["status"] == "needs_attention" else None,
        shortfall=progress.get("shortfall"),
        assembly_ref=progress.get("assembly_ref"),
        acoustic_review="pending",
        production_ready=False,
    )


def export(journal, folder):
    folder = Path(folder)
    with export_files(folder, journal.repo) as (staged, files):
        row = _read(journal)
        files.check(lambda: _read(journal))
        return _render(journal, row, folder, staged, files)


def _read(journal):
    with read_connection(journal.repo) as tx:
        return journal.read(tx=tx)


def _render(journal, row, folder, staged, files):
    from uuid import uuid5

    config, progress = ProductionConfig.model_validate(row["configuration"]), row["progress"]
    bind_directory(
        folder,
        "episode-binding.json",
        dict(
            run_id=str(journal.run_id),
            project_id=str(journal.project),
            configuration_hash=row["configuration_hash"],
        ),
        row["configuration"],
    )
    write_json(staged / "private/manifest.json", row["configuration"])
    for research_id in progress.get("research_jobs", []):
        export_research(
            ResearchJournal(journal.repo, journal.project, UUID(research_id)),
            folder / "research" / research_id,
            owner=files,
        )
    selected = None
    for run_id in progress.get("writing_runs", []):
        summary = export_run(
            journal.repo,
            journal.project,
            UUID(run_id),
            folder / "writing" / run_id,
            owner=files,
            optional=True,
        )
        if run_id == progress.get("writing_run_id"):
            selected = summary
    if row["status"] in ("assembled", "accepted"):
        # A native keep in the export is emitted only by the validated reading
        # outcome. Older episodes need not list that writing run as a child.
        if selected is None or "review_status" not in selected:
            from podgen.runtime.editorial.journal import WritingJournal
            from podgen.runtime.editorial.reading_validation import read_descriptor

            writing = WritingJournal(journal.repo, journal.project)
            outcome = read_descriptor(writing, UUID(progress["writing_run_id"]))
            if outcome is None or outcome.outcome["status"] != "keep":
                raise ContractError("episode_export_requires_native_keep_outcome")
            files.check(lambda: outcome.authorize(writing))
        elif selected["review_status"] != "keep" or "writer_material_request" in selected:
            raise ContractError("episode_export_requires_native_keep_outcome")
        audio = AudioJournal(journal.repo, journal.project, render_id(config))
        rounds = (progress.get("audio_verification") or {}).get("repair_rounds", 0)
        # A verified render that re-synthesized parts ends with its last repair assembly.
        assembly_id = uuid5(journal.run_id, "audio-assembly/1" + (f":repair:{rounds}" if rounds else ""))
        exported = export_assembly(audio, assembly_id, folder / "audio", owner=files)
        if exported["assembly_ref"] != progress["assembly_ref"]:
            raise ContractError("episode_export_assembly_mismatch")
    value = status(row)
    write_json(staged / "status.json", value)
    return value
