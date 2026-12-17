"""Register a bounded set of source operations in one metadata transaction."""

from dataclasses import replace

from podgen.domain.errors import Conflict
from podgen.persistence import artifact_batch
from podgen.persistence.acquisition_contracts import ROLES
from podgen.persistence.acquisition_policy import request_inputs
from podgen.persistence.acquisition_reads import load
from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.publication_plan import PublicationBatch, PublicationIdentities
from podgen.persistence.read_authorization import read_connection, read_operation
from podgen.persistence.runtime_records import validate_runtime_inputs

from .profile import load_profile

KEYS = (
    "request",
    "result",
    *(role + ":" + suffix for role in ROLES for suffix in ("outcome", "original", "extracted")),
)


def start(repo, project, jobs):
    # All operation locks are held. Publish the new requests together, but
    # retain independent recovery points for each original and extraction.
    refs = [{key: store.ref(key) for key in KEYS} for store, _ in jobs]
    targets = tuple(ref for group in refs for ref in group.values())

    def initialize(tx):
        rows = load(repo, project, targets)
        pending, required, initial = [], [], []
        for (store, request), keys in zip(jobs, refs, strict=True):
            records = {
                key: rows[ref.record_id]["payload"] if ref.record_id in rows else None
                for key, ref in keys.items()
            }
            initial.append(records)
            raw = request.model_dump(mode="json")
            if records["request"] is not None and records["request"] != raw:
                raise Conflict("source_acquisition_record_changed")
            if records["result"] is not None:
                continue
            if records["request"] is None:
                node = store.node("request", raw)
                pending.append(replace(node, key=str(store.operation)))
            else:
                required.extend(request_inputs(request))
        if pending:
            identities = PublicationIdentities(
                tx,
                (tx.get_transaction(), tx.get_nested_transaction()),
                project,
                frozenset(ref.record_id for ref in targets),
                rows,
            )
            artifact_batch.publish(
                repo, tx, project, PublicationBatch(runtimes=tuple(pending)), identities=identities
            )
        if required:
            validate_runtime_inputs(repo, tx, project, required, "project")
        profiles = {
            ref: load_profile(repo, project, ref)
            for ref in dict.fromkeys(
                req.profile_ref
                for (_, req), records in zip(jobs, initial, strict=True)
                if records["result"] is None
            )
        }
        return initial, profiles

    initial, profiles = archive_write(repo, project, initialize)
    results = []
    for (store, request), records in zip(jobs, initial, strict=True):
        store.initial = records
        saved = records["result"]
        results.append((profiles[request.profile_ref] if saved is None else None, saved))
    return results


def authorize_queued(store, request, *, source_ref=None):
    """A later download may start after other documents have crossed a network boundary."""
    refs = request_inputs(request)
    with read_operation(store.repo, fresh=True):
        if source_ref is not None:
            # This read also establishes current membership and execution parents.
            # Include the root in the project check for the generation audience.
            store.repo.authorize_runtime(store.project, source_ref)
            refs.append(source_ref)
        with read_connection(store.repo) as tx:
            store.repo.authorize_project(tx, store.project, write=True)
            validate_runtime_inputs(store.repo, tx, store.project, refs, "project")
