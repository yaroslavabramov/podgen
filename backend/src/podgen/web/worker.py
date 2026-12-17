"""Independent consumer process with bounded, isolated work lanes."""

import asyncio
import logging
from collections import Counter
from threading import Event
from time import monotonic

import psycopg
from sqlalchemy.exc import SQLAlchemyError

from .auditions import execution
from .diagnostics import Diagnostic
from .jobs import AUDITIONS, COMMANDS, CONTROL, delivery, production, runner

log = logging.getLogger(__name__)


class Worker:
    def __init__(
        self,
        queue,
        *,
        command_slots=1,
        preview_slots=1,
        executor=production.execute,
        audition_executor=execution.execute,
        observe=None,
    ):
        self.queue, self.executor, self.audition_executor = queue, executor, audition_executor
        self.observe = observe
        self.slots = {}
        if command_slots:
            self.slots[CONTROL] = 1
            if queue.paid:
                self.slots[COMMANDS] = command_slots
        if queue.previews and preview_slots:
            self.slots[AUDITIONS] = preview_slots
        if (
            min(command_slots, preview_slots) < 0
            or not self.slots
            or command_slots + (preview_slots if queue.previews else 0) > 3
        ):
            raise ValueError("worker_requires_one_to_three_active_slots")
        self.stopping = Event()
        self.active = Counter()
        self.consumers = []
        self.ready = Event()

    def stop(self):
        """Stop new deliveries. Let Procrastinate drain active tasks."""
        self.stopping.set()
        for consumer in self.consumers:
            consumer.stop()

    def execute(self, job):
        started = monotonic()
        result = None
        try:
            result = runner.execute(self.queue, job, self.executor, self.audition_executor)
            return result
        finally:
            if self.observe is not None:
                try:
                    self.observe(job, result, monotonic() - started)
                except Exception as error:
                    Diagnostic.METRICS_UNAVAILABLE.log(log, logging.WARNING, error)

    async def _recover(self, app):
        await delivery.abort_stalled(app, self.queue.local)
        await asyncio.to_thread(self.queue.recover)

    def occupied(self, lane):
        return self.active[lane]

    async def _run(self):
        app, self.consumers = delivery.consumers(self)
        async with app.open_async(), asyncio.TaskGroup() as tasks:
            if self.stopping.is_set():
                return
            await self._recover(app)
            running = [tasks.create_task(consumer.run()) for consumer in self.consumers]
            try:
                while not self.stopping.is_set() and any(c.worker_id is None for c in self.consumers):
                    await asyncio.sleep(0.05)
                self.ready.set()
                while not self.stopping.is_set():
                    done, _ = await asyncio.wait(running, timeout=30, return_when=asyncio.FIRST_COMPLETED)
                    if done:
                        break
                    try:
                        await self._recover(app)
                    except (SQLAlchemyError, psycopg.Error) as error:
                        Diagnostic.DATABASE_UNAVAILABLE.log(log, logging.WARNING, error)
            finally:
                self.ready.clear()
                self.stop()

    def run(self):
        asyncio.run(self._run())
