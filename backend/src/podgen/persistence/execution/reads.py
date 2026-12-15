"""Refresh disposable input metadata outside a failed owned read snapshot."""

from functools import wraps

from .live import StaleInputs


def current_inputs(method):
    @wraps(method)
    def read(repo, *args, **kwargs):
        refreshed = {}
        while True:
            try:
                return method(repo, *args, **kwargs)
            except StaleInputs as stale:
                state = repo._read_authorization.get()
                if state is not None:
                    if state.owner is None or state.owner.borrowers:
                        raise
                    state.owner.release()
                stale.check_retries(refreshed, limit=2)
                from .inputs import refresh_stale

                refresh_stale(repo, stale.project, stale.set_ids)

    return read


@current_inputs
def authorize_inputs(repo, store, run_id, *, action=False):
    from podgen.persistence.read_authorization import read_connection

    from .live import authorize

    with read_connection(repo) as tx:
        return authorize(repo, tx, store.project, store.sets[run_id]["set_id"], action=action)
