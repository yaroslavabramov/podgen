"""Freeze a writing run without importing its execution or model transports."""

from podgen.domain.canonical import digest
from podgen.domain.errors import AccessDenied, Conflict

from .contracts import command_payload
from .journal import EvaluationJournal
from .manifest import create_manifest
from .run_configuration import production_command


def prepare(source, command):
    """Pin native inputs/instructions/profiles without counting or generating."""

    if command.actor_id != source.repo.actor_id:
        raise AccessDenied()
    journal = EvaluationJournal(source.repo, command.project_id)
    with journal.lock(command.run_id):
        existing = journal.run(command.run_id)
        frozen = journal.manifest(command.run_id) if existing else None
        command = production_command(command, frozen_manifest=frozen)
        if existing:
            if existing["input_fingerprint"] != digest(command_payload(command)):
                raise Conflict("run_id_reused_with_different_input")
            return frozen
        materials = source.load(command)
        return create_manifest(source.repo, source.generation, command, journal, materials)
