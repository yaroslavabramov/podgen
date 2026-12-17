"""Caller-owned checks for provider calls and their durable dispatch intents."""

from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
from uuid import UUID

_CURRENT = ContextVar("podgen_dispatch_guards", default=())
_PENDING = ContextVar("podgen_dispatch_intent", default=None)


class DispatchStopped(Exception):
    """An owner stopped a new action; received work still needs durable capture."""


@dataclass(frozen=True)
class EpisodeFence:
    """The production owner whose pause/epoch must still hold at dispatch."""

    project_id: UUID
    actor_id: UUID
    run_id: UUID
    validate: Callable[[int, str], None]
    delivery_guarded: bool


@dataclass(frozen=True)
class _Guard:
    before: Callable
    commit: Callable | None
    hosted: bool
    episode: EpisodeFence | None
    checkpoint: Callable | None


@dataclass
class _Intent:
    kind: str
    identity: str
    checks: tuple
    episode: EpisodeFence | None
    checkpoint: Callable | None = None
    admitted: object | None = None
    writer: object | None = None
    committed: bool = False

    def confirm(self):
        self.committed = True


@contextmanager
def bind(callback, *, commit=None, hosted=False, episode=None, checkpoint=None):
    """Check inner scopes first. A durable intent can use a transaction-aware check."""
    token = _CURRENT.set((_Guard(callback, commit, hosted, episode, checkpoint), *_CURRENT.get()))
    try:
        yield
    finally:
        _CURRENT.reset(token)


def is_hosted():
    """A nested production scope or inherited provider thread cannot relax worker policy."""
    return any(guard.hosted for guard in _CURRENT.get())


def check_hosted_grant(kind, identity):
    """Pair a caller's own episode and source checks with the hosted job's live grant."""
    for guard in _CURRENT.get():
        if guard.hosted:
            guard.before(kind, identity)


def before_external(kind, identity):
    """An action without a durable intent (e.g. retrieving a known response)."""
    for guard in _CURRENT.get():
        guard.before(kind, identity)


@contextmanager
def publishing(kind, identity, *, checkpoint=False):
    """Bracket only the intent write, never provider I/O or receipt capture."""
    checks, episode, admission = [], None, None
    for guard in _CURRENT.get():
        if checkpoint and guard.checkpoint is not None and admission is None:
            admission = guard.checkpoint
        elif guard.commit is not None:
            checks.append(guard.commit)
        elif checkpoint and guard.episode is not None and episode is None:
            episode = guard.episode
        else:
            guard.before(kind, identity)
    if not checks and episode is None and admission is None:
        yield
        return
    intent = _Intent(kind, identity, tuple(checks), episode, admission)
    token = _PENDING.set(intent)
    try:
        yield
        if not intent.committed:
            # A replayed intent or an implementation missing the commit hook
            # cannot grant permission to send a billable request.
            raise DispatchStopped("dispatch_intent_not_inserted")
    finally:
        _PENDING.reset(token)


def write_checkpoint(tx, write):
    """The active delivery can admit a provider action in its intent statement."""
    intent = _PENDING.get()
    if intent is None or intent.checkpoint is None:
        return write()
    result = intent.checkpoint(intent.kind, intent.identity, write)
    intent.admitted = tx
    return result


def pending_episode():
    intent = _PENDING.get()
    return intent.episode if intent is not None else None


def record_intent_insert(tx, *, episode_state=None):
    """Bind only a fresh insert to the current dispatch, never a replay."""
    intent = _PENDING.get()
    if intent is not None:
        if intent.episode is not None:
            if episode_state is None:
                raise DispatchStopped("dispatch_episode_not_checked")
            intent.episode.validate(*episode_state)
        intent.writer = tx


def authorize_intent(tx):
    """Authorize after all archive work and acknowledge only a successful commit."""
    intent = _PENDING.get()
    if intent is None or intent.writer is not tx:
        return None
    if intent.checkpoint is not None and intent.admitted is not tx:
        raise DispatchStopped("dispatch_checkpoint_not_checked")
    for check in intent.checks:
        check(tx, intent.kind, intent.identity)
    return intent.confirm


def inherit(call):
    """Carry dispatch guards into a provider thread without copying any SQL snapshot."""
    guards = _CURRENT.get()

    @wraps(call)
    def invoke(*args, **kwargs):
        token = _CURRENT.set(guards)
        try:
            return call(*args, **kwargs)
        finally:
            _CURRENT.reset(token)

    return invoke
