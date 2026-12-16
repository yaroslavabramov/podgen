"""Verify exact source bindings and prepared access together in the current snapshot."""

from itertools import batched

from podgen.domain.canonical import digest
from podgen.domain.errors import AccessDenied
from podgen.persistence.database import query
from podgen.persistence.read_authorization import authorization_state, checked_node, read_connection

from .live import authorized_in_snapshot, decision, verify_decision
from .reads import current_inputs

_BINDINGS = """SELECT identity,binding,owner_project_id
    FROM execution_input_resources WHERE project_id=:p AND set_id=:s AND purpose='evaluation'
    AND resource_kind='binding' AND identity=ANY(CAST(:ids AS text[])) AND read_required"""


def _key(project, set_id, reference, blob):
    return ("execution_text_binding", project, set_id, reference, blob)


def _binding(reference, blob):
    return dict(ref=reference.model_dump(mode="json"), blob=blob.model_dump(mode="json"))


def _remember(repo, tx, project, set_id, requested, rows):
    found = {row["identity"]: row for row in rows}
    for identity, (reference, blob) in requested:
        binding = found.get(identity)
        if binding is None or binding["binding"] != _binding(reference, blob):
            raise AccessDenied()
        checked_node(
            repo,
            tx,
            _key(project, set_id, reference, blob),
            lambda binding=binding: binding["owner_project_id"],
        )


def source_decision(repo, project, requests, source_hashes):
    """Apply project-local text withdrawals in addition to the bound execution checks."""
    sql, params = decision(repo, project, requests)
    if source_hashes:
        sql = f"""SELECT d.stale_sets,d.allowed AND NOT EXISTS(
            SELECT 1 FROM blob_access_revocations WHERE project_id=:p AND sha256=ANY(CAST(:hashes AS text[]))
        ) AS allowed FROM ({sql}) d"""
        params.update(hashes=sorted(source_hashes))
    return sql, params


def check_bindings(repo, tx, project, set_id, bindings, *, action=False, source_hashes=()):
    """A run check, optional index revocations and the first text batch share one SQL snapshot."""
    state = authorization_state(repo, tx)
    pending = {
        digest(_binding(reference, blob)): (reference, blob)
        for reference, blob in dict.fromkeys(bindings)
        if state is None or _key(project, set_id, reference, blob) not in state.completed
    }
    groups = iter(batched(pending.items(), 64))
    if source_hashes or not authorized_in_snapshot(repo, tx, project, set_id, action=action):
        requests = [(set_id, action)]
        sql, params = source_decision(repo, project, requests, source_hashes)
        first = next(groups, ())
        if first:
            sql = f"SELECT a.*,b.* FROM ({sql}) a LEFT JOIN ({_BINDINGS}) b ON true"
            params.update(s=set_id, ids=[identity for identity, _ in first])
        rows = query(tx, sql, **params).mappings().all()
        verify_decision(repo, tx, project, requests, rows[0])
        if first:
            _remember(repo, tx, project, set_id, first, rows)
    for group in groups:
        rows = query(tx, _BINDINGS, p=project, s=set_id, ids=[identity for identity, _ in group]).mappings()
        _remember(repo, tx, project, set_id, group, rows)


@current_inputs
def authorize_texts(repo, store, run_id, project, bindings):
    set_id = store.sets[run_id]["set_id"]
    with read_connection(repo) as tx:
        bindings = tuple(bindings)
        check_bindings(repo, tx, project, set_id, bindings)

        def missing():
            raise AccessDenied()

        return {
            (reference, blob): checked_node(repo, tx, _key(project, set_id, reference, blob), missing)
            for reference, blob in bindings
        }


@current_inputs
def authorize_text(repo, store, run_id, project, reference, blob):
    return authorize_texts(repo, store, run_id, project, [(reference, blob)])[reference, blob]
