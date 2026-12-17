"""Step a native delivery manually when a test needs to interrupt execution."""

import asyncio

from podgen.persistence.database import one, query
from podgen.web.jobs import COMMANDS, JobExecution, delivery, lanes


def acknowledge(tx, worker, delivery):
    if delivery:
        query(tx, "SELECT procrastinate_finish_job_v1(:id,'succeeded',true)", id=delivery)
    query(tx, "SELECT procrastinate_unregister_worker_v1(:worker)", worker=worker)


class DeliveryDriver(JobExecution):
    def claim(self, lane=COMMANDS):
        if (lane == lanes.AUDITIONS and not self.previews) or (lane == COMMANDS and not self.paid):
            return None
        try:
            with self.database.transaction() as tx:
                worker = one(tx, "SELECT procrastinate_register_worker_v1() AS id")["id"]
                delivery = one(
                    tx,
                    "SELECT id FROM procrastinate_fetch_job_v2(CAST(:names AS varchar[]),:worker)",
                    names=lanes.queues(self.local, lane, self.paid),
                    worker=worker,
                )["id"]
                if delivery:
                    job = lanes.activate(tx, lane, self.local, delivery)
                    if result := self._check_claim(tx, job):
                        result["manual"], result["worker_id"] = True, worker
                        return result
                acknowledge(tx, worker, delivery)
        except lanes.Paused:
            return None

    def recover(self):
        async def abort():
            app = delivery.application(self.database)
            async with app.open_async():
                await delivery.abort_stalled(app, self.local)

        asyncio.run(abort())
        super().recover()

    def finish(self, job, *args, **kwargs):
        result = super().finish(job, *args, **kwargs)
        if job.get("manual"):
            with self.database.transaction() as tx:
                acknowledge(tx, job["worker_id"], job["delivery_id"])
        return result
