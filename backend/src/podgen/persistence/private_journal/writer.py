"""Commit the checkpoint, wire bytes, control state and semantic result atomically."""

from copy import deepcopy

from podgen.domain.dispatch import record_intent_insert
from podgen.domain.errors import Conflict, ContractError
from podgen.persistence.database import one
from podgen.persistence.execution.inputs import publish_with_refresh
from podgen.persistence.execution.live import authorize_many

from . import control, privacy, state, transaction_scope
from .accounting import changes, verify_previous
from .append import append
from .contracts import PrivateObjectUse
from .encoding import encode, entry_row
from .head import next_head, validate_transition
from .validation import validate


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


def _validate(repo, tx, project, command, basis, fingerprint):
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
    validate_transition(basis.head, command)
    control.validate(repo, tx, project, command, basis.head, basis.parents)


def commit(repo, project, command, *, previous=None):
    validate(command)
    command = deepcopy(command)
    facts = changes(command)
    body, fingerprint = encode(command)

    if previous is None and command.expected_revision:
        previous = state.head(repo, project, command.run_id)
    previous = deepcopy(previous)
    head = next_head(previous, command)
    row = entry_row(project, command, head, fingerprint, body, facts)

    def acquire(tx):
        return append(tx, repo, project, command, head, row)

    def write(tx, acquired):
        rows, refs = acquired
        basis = transaction_scope.verify(repo, tx, project, command, rows, refs, head)
        result = rows[0]
        _validate(repo, tx, project, command, basis, fingerprint)
        if basis.head != ({key: previous[key] for key in head} if previous else None):
            raise Conflict("private_checkpoint_revision_conflict")
        verify_previous(facts, basis.charges)
        if any(not 0 <= value <= 2**63 - 1 for value in head["accounting"].values()):
            raise ContractError("private_accounting_overflow")
        if result["collision"]:
            raise Conflict("private_archive_reference_already_owned")
        if result["mismatch"]:
            raise Conflict("private_object_reused_with_different_identity")
        if result["saved_revision"] != head["revision"]:
            raise Conflict("private_checkpoint_revision_conflict")
        aliases = result["aliases"]
        if aliases:
            privacy.protect_private_owned(tx, project, command.entry_id, aliases)
            # The SQL decision includes direct owners. A generic alias can
            # also make a previously public derivative private.
            authorize_many(repo, tx, project, basis.sets(command))
        descriptor = None
        if command.semantic_result is not None:
            from .semantic import publish

            descriptor = publish(repo, tx, project, command)
        if command.kind in {
            "count_intent",
            "count_receipt_count_intent",
            "count_receipt_submit_intent",
            "submit_intent",
        }:
            state = (result["episode_epoch"], result["desired_state"]) if "episode_epoch" in result else None
            record_intent_insert(tx, episode_state=state)
        return dict(
            entry_id=command.entry_id,
            content_hash=fingerprint,
            revision=head["revision"],
            head=head,
            created=True,
            **({"descriptor": descriptor} if descriptor is not None else {}),
        )

    try:
        return publish_with_refresh(repo, project, write, acquire=acquire)
    except _Replayed as replay:
        return replay.result
