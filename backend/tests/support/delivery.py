"""Single-step driver for tests that stop between a delivery and execution."""

from sqlalchemy.exc import IntegrityError

from podgen.persistence.database import one, query
from podgen.web.jobs import COMMANDS, JobExecution, lanes


class DeliveryDriver(JobExecution):
    def claim(self, lane=COMMANDS):
        if (lane == lanes.AUDITIONS and not self.previews) or (lane == COMMANDS and not self.paid):
            return None
        try:
            with self.database.transaction() as tx:
                names = lanes.queues(self.local, lane, self.paid)
                row = one(
                    tx,
                    "SELECT id FROM procrastinate_fetch_job_v2(CAST(:names AS varchar[]),NULL)",
                    names=names,
                )
                if not row["id"]:
                    return None
                job = lanes.activate(tx, lane, self.local, row["id"], self.lease_seconds)
                result = self._check_claim(tx, job)
                # Only the real worker owns a Procrastinate session. In manual tests
                # step over the transport acknowledgement and retain the execution lease.
                query(tx, "SELECT procrastinate_finish_job_v1(:id,'succeeded',true)", id=row["id"])
                return result
        except lanes.Paused:
            return None
        except IntegrityError as error:
            if error.orig.diag.constraint_name != lane.table + "_running":
                raise
            return None
