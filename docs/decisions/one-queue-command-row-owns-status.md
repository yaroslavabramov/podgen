# The command row owns job status; Procrastinate only delivers

Status: accepted, 2026-12-18

Context. Status lived in both `web_commands` and `procrastinate_jobs`, kept in
sync by a trigger, with separate recovery code for each side and an ownership
check against Procrastinate's table on every write.

Decision. `web_commands.status` (`queued`, `running`, `interrupted`, finished)
and its delivery ID are the only job state. Procrastinate schedules, locks and
retries deliveries through its public API. Writes check that the command is
still `running` under the same delivery. A watchdog interrupts running commands
whose worker stopped heartbeating.

Consequences. No calls to Procrastinate's internal SQL functions and no reads of
its tables for authorization. A worker that lost its heartbeat can write for up
to the watchdog interval before its command is interrupted.
