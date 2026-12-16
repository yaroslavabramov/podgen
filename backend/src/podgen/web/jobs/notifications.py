"""One disposable LISTEN session per consumer. Only committed rows carry work."""

import logging
from threading import Event, Thread

import psycopg

from podgen.persistence.database import one

from ..diagnostics import Diagnostic
from .scheduling import AUDITIONS, COMMANDS, CONTROL

log = logging.getLogger(__name__)


def _key(local, capability):
    scope = "hosted" if local is None else f"local:{local[0]}:{local[1]}"
    return f"podgen:worker:{scope}:{capability}"


def episode_lanes(store):
    """Bind the two liveness keys to the episode query's existing pg_locks snapshot."""
    local = None if store.hosted else (store.project, store.repo.actor_id)
    return dict(accept_lane=_key(local, "command"), paid_lane=_key(local, "paid"))


def available(store, *, preview=False, paid=True, tx=None):
    """Admission hint. Multiple workers can advertise the same lane concurrently."""
    if tx is None:
        with store.repo.database.read_transaction() as connection:
            return available(store, preview=preview, paid=paid, tx=connection)
    local = None if store.hosted else (store.project, store.repo.actor_id)
    return worker_available(tx, local=local, preview=preview, paid=paid)


def worker_available(tx, *, local=None, preview=False, paid=True):
    """Check a consumer lane independently of the platform spending switch."""
    key = _key(local, "preview" if preview else "paid" if paid else "command")
    return bool(
        one(
            tx,
            """SELECT 1 FROM pg_locks WHERE locktype='advisory' AND mode='ShareLock' AND granted
              AND database=(SELECT oid FROM pg_database WHERE datname=current_database())
              AND classid=CAST((hashtextextended(:key,0)>>32) & 4294967295 AS oid)
              AND objid=CAST(hashtextextended(:key,0) & 4294967295 AS oid)
              AND objsubid=1 LIMIT 1""",
            key=key,
        )
    )


class Listener(Thread):
    def __init__(self, queue, lanes, stopping, changed, progressing):
        super().__init__(name="podgen-listener", daemon=True)
        self.stopping, self.changed, self.progressing = stopping, changed, progressing
        self.connected, self.ready = Event(), Event()
        self.engine = queue.database.engine
        self.keys = []
        if CONTROL in lanes:
            self.keys.append(_key(queue.local, "command"))
        if COMMANDS in lanes:
            self.keys.append(_key(queue.local, "paid"))
        if AUDITIONS in lanes:
            self.keys.append(_key(queue.local, "preview"))

    def _advertise(self, session):
        # Keep receiving notifications while a stalled scheduler recovers.
        # Only this disposable connection owns the worker's availability locks.
        if self.progressing():
            if not self.ready.is_set():
                session.execute(
                    "SELECT pg_advisory_lock_shared(hashtextextended(k,0)) FROM unnest(%s::text[]) k",
                    (self.keys,),
                )
                self.ready.set()
        elif self.ready.is_set():
            self.ready.clear()
            session.execute("SELECT pg_advisory_unlock_all()")

    def run(self):
        args, options = self.engine.dialect.create_connect_args(self.engine.url)
        options.setdefault("connect_timeout", 5)
        backoff = 1
        while not self.stopping.is_set():
            try:
                # No pooled connection may inherit LISTEN state or liveness locks.
                with psycopg.connect(*args, **options, autocommit=True) as session:
                    session.execute("LISTEN podgen_web_jobs")
                    self.connected.set()
                    self.changed.set()  # Read the durable queue after every reconnect.
                    backoff = 1
                    while not self.stopping.is_set():
                        self._advertise(session)
                        for _ in session.notifies(timeout=0.5):
                            self.changed.set()
                            if self.stopping.is_set():
                                break
            except psycopg.Error as error:
                log.warning(Diagnostic.LISTENER_DISCONNECTED, type(error).__name__)
            finally:
                self.connected.clear()
                self.ready.clear()
                self.changed.set()
            self.stopping.wait(backoff)
            backoff = min(backoff * 2, 30)
