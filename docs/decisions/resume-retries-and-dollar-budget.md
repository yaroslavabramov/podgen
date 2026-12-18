# Resume retries automatically; the dollar budget is the only grant

Status: accepted, 2026-12-18

Context. Recovery had a named CLI mode per failure (credit refusal, input
budget, plan targets, readmission, anchor repair) and every model call was
preceded by a remote token count.

Decision. Each step has an idempotency key and a saved result in PostgreSQL;
resume continues from the first unfinished step. Refused or unacknowledged
requests are retried on resume within the technical recovery limit. Input size
is estimated locally; provider-reported usage settles cost. Spending is bounded
by the episode dollar limit and the global stop switch; raising a refused limit
is the only explicit operator action.

Consequences. No remote token counts, per-service request quotas or local byte
ceilings. After a worker crash one call can be paid twice; the per-episode dollar
limit bounds that cost.
