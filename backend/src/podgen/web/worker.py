"""Independent consumer process with bounded, isolated work lanes."""

import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Event
from time import monotonic

from sqlalchemy.exc import SQLAlchemyError

from .auditions import execution
from .diagnostics import Diagnostic
from .jobs import AUDITIONS, COMMANDS, CONTROL, production, runner
from .jobs.notifications import Listener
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
        self.stopping, self.changed = Event(), Event()
        self.active = {}
        self._ready_until = 0
        self.listener = Listener(
            queue, self.slots, self.stopping, self.changed, lambda: monotonic() < self._ready_until
        )
        self.ready = self.listener.ready

    def stop(self):
        """Stop claiming. Keep renewing current jobs while providers return."""
        self.stopping.set()
        self.changed.set()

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

    def _collect(self):
        for future in list(self.active):
            if future.done():
                del self.active[future]
                try:
                    future.result()
                except Exception as error:
                    # A failed or uncertain terminal commit is never submitted
                    # again. The expired lease will surface it for reconciliation.
                    log.error(Diagnostic.SETTLEMENT_FAILED, type(error).__name__)

    def occupied(self, lane):
        # Metrics may sample while a worker claims or settles a job.
        return sum(owner == lane for owner, _ in tuple(self.active.values()))

    def _admit(self, pools):
        capacity = {lane: size - self.occupied(lane) for lane, size in self.slots.items()}
        started = monotonic()
        schedule = self.queue.schedule({lane for lane, count in capacity.items() if count})
        deadline = None if schedule.delay is None else started + schedule.delay
        for lane, count in capacity.items():
            if lane not in schedule.ready:
                continue
            for slot in range(count):
                if self.stopping.is_set() or not self.listener.connected.is_set():
                    return 0
                job = self.queue.claim(lane)
                if not job:
                    # An eligible queue can be owned by a different worker
                    # or a short-lived grant lock. Retry independently of the
                    # lease sweeper, including when a lock simply rolls back.
                    if not slot:
                        retry = monotonic() + 1
                        deadline = min(deadline, retry) if deadline is not None else retry
                    break
                future = pools[lane].submit(self.execute, job)
                self.active[future] = (lane, job)
                future.add_done_callback(lambda _: self.changed.set())
        return None if deadline is None else max(0, deadline - monotonic())

    def _serve(self, pools):
        interval = self.queue.lease_seconds / 3
        heartbeat = monotonic() + interval
        while True:
            self.changed.clear()
            self._collect()
            if self.stopping.is_set() and not self.active:
                return
            timeout = None
            try:
                if self.active and monotonic() >= heartbeat:
                    lost = self.queue.renew([job for _, job in self.active.values()])
                    if lost:
                        log.warning(Diagnostic.LEASE_LOST, len(lost))
                    heartbeat = monotonic() + interval
                if self.listener.connected.is_set() and not self.stopping.is_set():
                    if not self.active:
                        heartbeat = monotonic() + interval
                    timeout = self._admit(pools)
                    self._ready_until = monotonic() + 2 * interval
                else:
                    self._ready_until = 0
                if self.active:
                    until_renewal = max(0, heartbeat - monotonic())
                    timeout = until_renewal if timeout is None else min(timeout, until_renewal)
            except SQLAlchemyError as error:
                self._ready_until = 0
                log.warning(Diagnostic.WORKER_DATABASE_UNAVAILABLE, type(error).__name__)
                timeout = min(1, interval)
            # Rescan durable rows periodically even if a notification is lost.
            self.changed.wait(interval if timeout is None else min(interval, timeout))

    def run(self):
        with ExitStack() as stack:
            pools = {
                lane: stack.enter_context(
                    ThreadPoolExecutor(max_workers=size, thread_name_prefix=f"podgen-{lane.kind}")
                )
                for lane, size in self.slots.items()
            }
            self.listener.start()
            try:
                self._serve(pools)
            finally:
                self.stop()
                self.listener.join()
