"""Publish an immutable checkpoint with at most one upload and a fenced compare-and-swap."""

from copy import deepcopy
from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError

from podgen.domain.dispatch import record_intent_insert
from podgen.domain.errors import Conflict, ContractError
from podgen.persistence.database import one, query
from podgen.persistence.execution.inputs import publish_with_refresh
from podgen.persistence.execution.live import authorize_many
from podgen.persistence.execution.reads import current_inputs
from podgen.persistence.read_authorization import authorized_read

from . import bindings, control, privacy, transaction_scope
from .accounting import changes
from .append import append
from .contracts import Checkpoint, PrivateBytes, PrivateObjectUse
from .encoding import encode, entry_row
from .head import next_head
from .objects import upload
from .validation import validate


@dataclass(frozen=True)
class Publication:
    command: Checkpoint
    basis: transaction_scope.Basis
    head: dict
    row: dict


class _Replayed(Exception):
    """Stop the write transaction without acknowledging a new dispatch."""

    def __init__(self, row):
        self.result = dict(row, created=False, head=None)


def _resolve(tx, project, command, fingerprint):
    row = one(
        tx,
        """SELECT entry_id,content_hash,revision FROM execution_entries
           WHERE project_id=:p AND run_id=:r AND commit_key=:key""",
        p=project,
        r=command.run_id,
        key=command.commit_key,
    )
    if row is None:
        raise Conflict("private_checkpoint_revision_conflict")
    if row["content_hash"] != fingerprint:
        raise Conflict("private_checkpoint_reused_with_different_content")
    raise _Replayed(row)


def _prepare(repo, tx, project, command, body, fingerprint):
    basis = transaction_scope.load(repo, tx, project, command)
    bindings.validate(tx, project, command, basis.parents)
    for obj in command.objects.values():
        if isinstance(obj, PrivateObjectUse):
            parent = basis.parents.get(obj.owner_entry_id)
            if (
                parent is None
                or obj.reference.model_dump(mode="json") not in parent["owned_objects"].values()
            ):
                raise ContractError("private_object_use_owner_mismatch")
    if basis.revision != command.expected_revision:
        _resolve(tx, project, command, fingerprint)
    control.validate(repo, tx, project, command, basis.head, basis.parents)
    charges = changes(command, basis.charges)
    head = next_head(basis.head, command)
    row = entry_row(project, command, head, fingerprint, body, charges)
    return Publication(command, basis, head, row)


@current_inputs
def _preflight(repo, project, command, body, fingerprint):
    with repo.database.read_transaction() as tx, authorized_read(repo, tx):
        return _prepare(repo, tx, project, command, body, fingerprint)


def _publish(repo, project, command, body, fingerprint):
    values = {obj.reference: obj for obj in command.objects.values() if isinstance(obj, PrivateBytes)}
    versions = {}
    staged = None
    if values:
        staged = _preflight(repo, project, command, body, fingerprint)
        versions = upload(repo, project, list(values.values()))

    def acquire(tx):
        # The preflight data remains valid only if the whole run has the
        # expected revision. A changed revision cannot apply a stale delta.
        publication = staged or _prepare(repo, tx, project, command, body, fingerprint)
        result = append(tx, repo, project, publication, uploaded=staged is not None, versions=versions)
        if staged is not None:
            # A rebuilt input generation must still declare these exact bindings.
            bindings.validate(tx, project, command, publication.basis.parents)
        if result["current_revision"] != command.expected_revision:
            _resolve(tx, project, command, fingerprint)
        state = (result["episode_epoch"], result["desired_state"]) if "episode_epoch" in result else None
        return dict(role=result["role"]), (publication, result["aliases"], state)

    def finish(tx, acquired):
        publication, aliases, state = acquired
        if aliases:
            privacy.protect_private_owned(tx, project, command.entry_id, aliases)
            # The SQL decision includes direct owners. A generic alias can
            # also make a previously public derivative private.
            authorize_many(repo, tx, project, publication.basis.sets(command))
        if command.semantic_result is not None:
            from .semantic import publish

            publish(repo, tx, project, command)
        if command.kind == "legacy_adopted":
            query(
                tx,
                """UPDATE evaluation_writing_runs SET execution_storage='private/3'
                WHERE project_id=:p AND run_id=:r AND execution_storage='legacy'""",
                p=project,
                r=command.run_id,
            )
        if command.kind in {
            "count_intent",
            "count_receipt_count_intent",
            "count_receipt_submit_intent",
            "submit_intent",
        }:
            record_intent_insert(tx, episode_state=state)
        return dict(
            entry_id=command.entry_id,
            content_hash=fingerprint,
            revision=publication.head["revision"],
            head=publication.head,
            created=True,
        )

    return publish_with_refresh(repo, project, finish, acquire=acquire)


def commit(repo, project, command):
    validate(command)
    command = deepcopy(command)
    body, fingerprint = encode(command)
    try:
        try:
            return _publish(repo, project, command, body, fingerprint)
        except IntegrityError as error:
            if (
                getattr(getattr(error.orig, "diag", None), "constraint_name", None)
                != "execution_entries_project_id_run_id_commit_key_key"
            ):
                raise
            # A concurrent acknowledgement must match the entire command.
            _preflight(repo, project, command, body, fingerprint)
            raise
    except _Replayed as replay:
        return replay.result
