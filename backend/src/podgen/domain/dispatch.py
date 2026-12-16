"""Caller-owned checks for provider calls and their durable dispatch intents."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps

_CURRENT = ContextVar("podgen_dispatch_guards", default=())
_PENDING = ContextVar("podgen_dispatch_intent", default=None)


class DispatchStopped(Exception):
    """An owner stopped a new action; received work still needs durable capture."""


@dataclass
class _Intent:
    kind: str
    identity: str
    checks: tuple
    writer: object | None = None
    committed: bool = False

    def confirm(self):
        self.committed = True


@contextmanager
def bind(callback, *, commit=None, hosted=False):
    """Check inner scopes first. A durable intent can use a transaction-aware check."""
    token = _CURRENT.set(((callback, commit, hosted), *_CURRENT.get()))
    try:
        yield
    finally:
        _CURRENT.reset(token)


def is_hosted():
    """A nested production scope or inherited provider thread cannot relax worker policy."""
    return any(hosted for _, _, hosted in _CURRENT.get())


def check_hosted_grant(kind, identity):
    """Pair a caller's own episode and source checks with the hosted job's live grant."""
    for callback, _, hosted in _CURRENT.get():
        if hosted:
            callback(kind, identity)


def before_external(kind, identity):
    """An action without a durable intent (e.g. retrieving a known response)."""
    for callback, _, _ in _CURRENT.get():
        callback(kind, identity)


@contextmanager
def publishing(kind, identity):
    """Bracket only the intent write, never provider I/O or receipt capture."""
    checks = []
    for callback, commit, _ in _CURRENT.get():
        if commit is None:
            callback(kind, identity)
        else:
            checks.append(commit)
    if not checks:
        yield
        return
    intent = _Intent(kind, identity, tuple(checks))
    token = _PENDING.set(intent)
    try:
        yield
        if not intent.committed:
            # A replayed intent or an implementation missing the commit hook
            # cannot grant permission to send a billable request.
            raise DispatchStopped("dispatch_intent_not_inserted")
    finally:
        _PENDING.reset(token)


def record_intent_insert(tx):
    """Bind only a fresh insert to the current dispatch, never a replay."""
    intent = _PENDING.get()
    if intent is not None:
        intent.writer = tx


def authorize_intent(tx):
    """Authorize after all archive work and acknowledge only a successful commit."""
    intent = _PENDING.get()
    if intent is None or intent.writer is not tx:
        return None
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
