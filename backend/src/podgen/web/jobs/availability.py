"""Advertise capability for HTTP admission for the lifetime of a healthy worker."""

import asyncio
import logging
from time import monotonic

import psycopg
from sqlalchemy.exc import SQLAlchemyError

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


async def advertise(service, conninfo):
    """Procrastinate registers workers, but does not publish which queues they serve."""
    capabilities = {CONTROL: "command", COMMANDS: "paid", AUDITIONS: "preview"}
    keys = [_key(service.queue.local, capabilities[lane]) for lane in service.slots]
    while not service.stopping.is_set():
        try:
            async with await psycopg.AsyncConnection.connect(conninfo, autocommit=True) as session:
                await asyncio.to_thread(service.queue.recover)
                while any(c.worker_id is None for c in service.consumers):
                    await asyncio.sleep(0.05)
                ids = [c.worker_id for c in service.consumers]
                await session.execute(
                    "SELECT pg_advisory_lock_shared(hashtextextended(k,0)) FROM unnest(%s::text[]) k",
                    (keys,),
                )
                service.ready.set()
                check_at = monotonic() + 30
                while not service.stopping.is_set():
                    await asyncio.sleep(2)
                    if monotonic() >= check_at:
                        await asyncio.to_thread(service.queue.recover)
                        check_at = monotonic() + 30
                    registered = await session.execute(
                        "SELECT count(*) FROM procrastinate_workers WHERE id=ANY(%s)", (ids,)
                    )
                    if (await registered.fetchone())[0] != len(ids):
                        service.stop()
                        return
        except (psycopg.Error, SQLAlchemyError) as error:
            log.warning(Diagnostic.AVAILABILITY_DISCONNECTED, type(error).__name__)
        finally:
            service.ready.clear()
        await asyncio.sleep(1)
