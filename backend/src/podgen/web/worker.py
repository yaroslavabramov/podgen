"""Independent consumer process with bounded, isolated work lanes."""

import asyncio
import logging
from threading import Event
from time import monotonic

from sqlalchemy.exc import SQLAlchemyError

from .auditions import execution
from .diagnostics import Diagnostic
from .jobs import AUDITIONS, COMMANDS, CONTROL, delivery, production, runner
from .jobs.notifications import Availability
from .jobs.notifications import available as available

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
        self.active = {}
        self.consumers = []
        self._ready_until = 0
        self.availability = Availability(queue, self.slots, self.stopping, self._accepting)
        self.ready = self.availability.ready

    def _accepting(self):
        return monotonic() < self._ready_until and all(c.worker_id is not None for c in self.consumers)

    def stop(self):
        """Stop new deliveries. Let Procrastinate drain tasks while we maintain their leases."""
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
        # Metrics may sample while a worker claims or settles a job.
        return sum(owner == lane for owner, _ in tuple(self.active.values()))

    async def _maintain(self, drained):
        interval = self.queue.lease_seconds / 3
        while not drained.is_set():
            try:
                jobs = [job for _, job in self.active.values()]
                if jobs:
                    lost = await asyncio.to_thread(self.queue.renew, jobs)
                    if lost:
                        log.warning(Diagnostic.LEASE_LOST, len(lost))
                await asyncio.to_thread(self.queue.recover)
                self._ready_until = monotonic() + 2 * interval
            except SQLAlchemyError as error:
                self._ready_until = 0
                log.warning(Diagnostic.WORKER_DATABASE_UNAVAILABLE, type(error).__name__)
            try:
                await asyncio.wait_for(drained.wait(), interval if self._ready_until else min(interval, 1))
            except TimeoutError:
                pass

    async def _run(self):
        app, self.consumers = delivery.consumers(self)
        async with app.open_async(), asyncio.TaskGroup() as tasks:
            if self.stopping.is_set():
                return
            running = [tasks.create_task(consumer.run()) for consumer in self.consumers]
            drained = asyncio.Event()
            tasks.create_task(self._maintain(drained))
            try:
                # All lanes share one subscription. If a consumer exits,
                # stop advertising and drain its siblings with leases intact.
                await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)
                self.stop()
                await asyncio.gather(*running)
            finally:
                drained.set()
                self.stop()

    def run(self):
        asyncio.run(self._run())
