"""Independent consumer process with bounded, isolated work lanes."""

import asyncio
import logging
from collections import Counter
from threading import Event
from time import monotonic

from .auditions import execution
from .diagnostics import Diagnostic
from .jobs import AUDITIONS, COMMANDS, CONTROL, delivery, production, runner
from .jobs.availability import advertise
from .jobs.availability import available as available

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
                    log.warning(Diagnostic.METRICS_UNAVAILABLE, type(error).__name__)

    def occupied(self, lane):
        return self.active[lane]

    async def _run(self):
        app, self.consumers, conninfo = delivery.consumers(self)
        async with app.open_async(), asyncio.TaskGroup() as tasks:
            if self.stopping.is_set():
                return
            running = [tasks.create_task(consumer.run()) for consumer in self.consumers]
            availability = tasks.create_task(advertise(self, conninfo))
            try:
                await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)
            finally:
                self.stop()
                availability.cancel()

    def run(self):
        asyncio.run(self._run())
