"""Stage identity and direct current-state reads for the private execution journal."""

from podgen.persistence.read_authorization import read_connection


def project_attempts_many(repo, project, run_id, stages):
    from .current_state import attempts_many

    with read_connection(repo) as tx:
        return attempts_many(repo, tx, project, run_id, stages)
