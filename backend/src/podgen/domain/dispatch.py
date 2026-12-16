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
    checked: bool = False


@contextmanager
def bind(callback, *, commit=None):
    """Check inner scopes first. A durable intent can use a transaction-aware check."""
    token = _CURRENT.set(((callback, commit), *_CURRENT.get()))
    try:
        yield
    finally:
        _CURRENT.reset(token)


def before_external(kind, identity):
    """An action without a durable intent (e.g. retrieving a known response)."""
    for callback, _ in _CURRENT.get():
        callback(kind, identity)


@contextmanager
def publishing(kind, identity):
    """Bracket only the intent write, never provider I/O or receipt capture."""
    checks = []
    for callback, commit in _CURRENT.get():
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
        if not intent.checked:
            # A replayed intent or an implementation missing the commit hook
            # cannot grant permission to send a billable request.
            raise DispatchStopped("dispatch_intent_not_inserted")
    finally:
        _PENDING.reset(token)


def commit_intent(tx):
    """Check the current lease and reserve the action in the intent transaction."""
    intent = _PENDING.get()
    if intent is not None:
        for check in intent.checks:
            check(tx, intent.kind, intent.identity)
        intent.checked = True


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
