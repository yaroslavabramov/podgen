"""Admit sources once per run. Each step references the last input it used."""

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied
from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.database import one
from podgen.persistence.execution.bindings import bind_references
from podgen.persistence.execution.live import authorize
from podgen.persistence.project_access import locked_member

from . import metadata_access
from .lineage import lineage


def latest(tx, project, run_id):
    return one(
        tx,
        "SELECT max(id) AS last_id FROM writing_inputs WHERE project_id=:p AND run_id=:r",
        p=project,
        r=run_id,
    )["last_id"]


def _public_inputs(repo, tx, project, run_id, refs):
    # A private request or reply already belongs to a writing step. It cannot
    # also be a project input, or grant generation access to its contents.
    candidates = [ref.record_id for ref in refs if isinstance(ref, RuntimeRef)]
    if not candidates:
        return refs
    rows = metadata_access.read_entries(
        repo,
        tx,
        project,
        "e.run_id,e.last_input_id,c.record_id,c.record_kind",
        "c.record_id=ANY(CAST(:ids AS uuid[]))",
        ids=candidates,
    )
    owners = {row["run_id"] for row in rows}
    if owners - {run_id} and not owners.issubset(lineage(tx, project, run_id)):
        raise AccessDenied()
    return set(refs) - {RuntimeRef(record_id=r["record_id"], record_kind=r["record_kind"]) for r in rows}


def bind(repo, project, run_id, *, generation=(), evaluation=()):
    """The publication fence serializes admissions before PostgreSQL allocates IDs."""

    def acquire(tx):
        row = one(
            tx,
            f"""WITH {locked_member(repo, project)}
            SELECT member.role,w.manifest_id,
                (SELECT max(id) FROM writing_inputs WHERE project_id=:p AND run_id=:r) AS last_id
            FROM member CROSS JOIN evaluation_writing_runs w
            WHERE w.project_id=:p AND w.run_id=:r AND w.actor_id=:actor""",
            p=project,
            r=run_id,
            actor=repo.actor_id,
        )
        if row is None or repo.purpose != "evaluation":
            raise AccessDenied()
        return dict(role=row["role"]), row

    def write(tx, row):
        repo.authorize_project(tx, project, write=True)
        last = row["last_id"]
        if last is not None:
            authorize(repo, tx, project, last)
        refs = _public_inputs(repo, tx, project, run_id, evaluation)
        if not refs and not generation and last is None:
            refs = (RuntimeRef(record_kind="context_assembly", record_id=row["manifest_id"]),)
        for purpose, roots in (("generation", generation), ("evaluation", refs)):
            if roots:
                reader = repo.for_purpose(purpose)
                last = bind_references(reader, tx, project, run_id, roots) or last
        return last

    return archive_write(repo, project, write, acquire=acquire)
