"""Advertise capability for HTTP admission for the lifetime of a healthy worker."""

import asyncio
import logging
from threading import Event

import procrastinate
import psycopg
from psycopg import sql

from podgen.persistence.database import one

from ..diagnostics import Diagnostic
from .lanes import AUDITIONS, COMMANDS, CONTROL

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


class WorkerConnector(procrastinate.PsycopgConnector):
    """One short-query connection and one LISTEN session for all lanes."""

    def __init__(self, conninfo, availability):
        super().__init__(conninfo=conninfo, min_size=1, max_size=1)
        self.availability = availability
        self.conninfo = conninfo
        self.callbacks = {}
        self.subscribed = asyncio.Barrier(len(availability.keys))
        self.listener = None

    async def listen_notify(self, on_notification, channels):
        # Each consumer registers its own disjoint set of channels. They
        # share one socket, its reconnection and its cancellation lifetime.
        self.callbacks.update(dict.fromkeys(channels, on_notification))
        await self.subscribed.wait()
        if self.listener is None:
            self.listener = asyncio.create_task(self.availability.run(self.conninfo, self.callbacks))
        await self.listener


class Availability:
    def __init__(self, queue, lanes, stopping, progressing):
        self.stopping, self.progressing = stopping, progressing
        self.connected, self.ready = Event(), Event()
        self.keys = []
        if CONTROL in lanes:
            self.keys.append(_key(queue.local, "command"))
        if COMMANDS in lanes:
            self.keys.append(_key(queue.local, "paid"))
        if AUDITIONS in lanes:
            self.keys.append(_key(queue.local, "preview"))

    async def _advertise(self, session):
        if self.progressing():
            if not self.ready.is_set():
                await session.execute(
                    "SELECT pg_advisory_lock_shared(hashtextextended(k,0)) FROM unnest(%s::text[]) k",
                    (self.keys,),
                )
                self.ready.set()
        elif self.ready.is_set():
            self.ready.clear()
            await session.execute("SELECT pg_advisory_unlock_all()")

    async def run(self, conninfo, callbacks):
        backoff = 1
        while not self.stopping.is_set():
            try:
                async with await psycopg.AsyncConnection.connect(conninfo, autocommit=True) as session:
                    for channel in callbacks:
                        await session.execute(sql.SQL("LISTEN {}").format(sql.Identifier(channel)))
                    self.connected.set()
                    backoff = 1
                    while not self.stopping.is_set():
                        await self._advertise(session)
                        async for message in session.notifies(timeout=0.5):
                            await callbacks[message.channel](channel=message.channel, payload=message.payload)
            except psycopg.Error as error:
                log.warning(Diagnostic.AVAILABILITY_DISCONNECTED, type(error).__name__)
            finally:
                self.connected.clear()
                self.ready.clear()
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30)
