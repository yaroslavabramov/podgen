"""Keep the worker and attempt on Procrastinate's two job acknowledgements."""

from procrastinate.manager import JobManager

# The native functions take only a job ID. Lock the exact claim before calling
# either function so that pruning and reassignment cannot race this statement.
_OWNED = """
    WITH owned AS (
        SELECT id FROM procrastinate_jobs
        WHERE id=%(job_id)s AND status='doing' AND worker_id=%(worker_id)s AND attempts=%(attempts)s
        FOR UPDATE
    )
"""


class WorkerJobManager(JobManager):
    async def finish_job(self, job, status, delete_job):
        await self.connector.execute_query_async(
            query=_OWNED + "SELECT procrastinate_finish_job_v1(id, %(status)s, %(delete_job)s) FROM owned",
            job_id=job.id,
            worker_id=job.worker_id,
            attempts=job.attempts,
            status=status.value,
            delete_job=delete_job,
        )

    async def retry_job(self, job, retry_at=None, priority=None, queue=None, lock=None):
        await self.connector.execute_query_async(
            query=_OWNED
            + """SELECT procrastinate_retry_job_v2(
                id, COALESCE(%(retry_at)s, now()), %(priority)s, %(queue)s, %(lock)s
            ) FROM owned""",
            job_id=job.id,
            worker_id=job.worker_id,
            attempts=job.attempts,
            retry_at=retry_at,
            priority=priority,
            queue=queue,
            lock=lock,
        )
