"""Pause only before a new external action; capture never consults pause state."""

from contextlib import contextmanager

from podgen.domain.dispatch import DispatchStopped, EpisodeFence
from podgen.domain.dispatch import bind as bind_dispatch


class ProductionPaused(DispatchStopped):
    pass


class ProductionSuperseded(DispatchStopped):
    pass


@contextmanager
def bind(journal, epoch):
    fence = EpisodeFence(
        journal.project,
        journal.repo.actor_id,
        journal.run_id,
        lambda current, desired: verify(epoch, current, desired),
        delivery_guarded=journal.delivery_guard is not None,
    )
    with bind_dispatch(lambda kind, identity: journal.check_dispatch(epoch), episode=fence):
        yield


def verify(expected, current, desired):
    if current != expected:
        raise ProductionSuperseded()
    if desired == "paused":
        raise ProductionPaused()
