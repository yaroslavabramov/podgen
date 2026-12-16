"""One registry per process. Labels have a closed vocabulary and never include customer data."""

from shutil import disk_usage
from tempfile import gettempdir
from time import monotonic

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, ProcessCollector
from sqlalchemy import event

from podgen.persistence.database import one, query

from ..jobs.scheduling import AUDITIONS, COMMANDS


class Metrics:
    def __init__(self, database):
        self.database = database
        self.registry = CollectorRegistry()
        ProcessCollector(registry=self.registry)
        self.gauge("scratch_free_bytes", "Available bytes for temporary objects.").set_function(
            lambda: disk_usage(gettempdir()).free
        )
        pool = database.engine.pool
        self.gauge("database_connections", "Checked-out pooled connections.").set_function(pool.checkedout)
        if database.connection_limit is not None:
            self.gauge("database_pool_limit", "Maximum pooled connections including bursts.").set(
                database.connection_limit
            )
        self.statements = Counter(
            "podgen_database_statements", "Application statements sent to PostgreSQL.", registry=self.registry
        )
        self.pool_wait = Counter(
            "podgen_database_timeouts", "Database pool timeouts.", registry=self.registry
        )
        database.observe_pool_timeouts(self.pool_wait.inc)
        event.listen(database.engine, "before_cursor_execute", self._count)

    def refresh(self):
        """Process counters are updated locally. A worker also reports durable backlog."""

    def _count(self, *_):
        self.statements.inc()

    def gauge(self, name, description, labels=()):
        return Gauge("podgen_" + name, description, labels, registry=self.registry)

    def close(self):
        self.database.observe_pool_timeouts(None)
        event.remove(self.database.engine, "before_cursor_execute", self._count)


class HTTPMetrics(Metrics):
    def __init__(self, database, traffic):
        super().__init__(database)
        self.gauge("http_active", "In-flight requests.").set_function(lambda: traffic.active)
        self.gauge("media_active", "In-flight playback or download requests.").set_function(
            lambda: traffic.media
        )
        self.responses = Counter(
            "podgen_http_responses",
            "Responses by operation and status.",
            ("operation", "status"),
            registry=self.registry,
        )
        self.duration = Histogram(
            "podgen_http_duration_seconds",
            "Time through final response byte.",
            ("operation",),
            registry=self.registry,
        )

    def record(self, scope, started, status):
        operation = getattr(scope.get("route"), "name", None) or "unmatched"
        self.responses.labels(operation, str(status)).inc()
        self.duration.labels(operation).observe(monotonic() - started)


def _pending(lane):
    # Keep each predicate identical to its partial queue index. PostgreSQL may
    # otherwise scan every completed audition to answer a two-state IN filter.
    return f"""SELECT '{lane.kind}' AS lane, COUNT(*) AS due,
        COALESCE(EXTRACT(EPOCH FROM now()-MIN(available_at)),0) AS age,
        (SELECT count(*) FROM {lane.table}
          WHERE status='running' AND lease_until<=now() AND initiator_id IS NOT NULL) AS expired
      FROM {lane.table}
      WHERE status='queued' AND available_at<=now() AND initiator_id IS NOT NULL"""


class WorkerMetrics(Metrics):
    def __init__(self, worker):
        super().__init__(worker.queue.database)
        self.terminal = Counter(
            "podgen_worker_results",
            "Claim attempts including handoffs and lost leases.",
            ("lane", "outcome"),
            registry=self.registry,
        )
        self.wait = Histogram(
            "podgen_queue_delay_seconds",
            "Time from due to claimed.",
            ("lane",),
            buckets=(0.1, 0.5, 1, 5, 15, 60, 300, 1800),
            registry=self.registry,
        )
        self.duration = Histogram(
            "podgen_worker_duration_seconds",
            "Time from claim to release.",
            ("lane",),
            buckets=(1, 5, 15, 60, 300, 900, 1800, 3600, 7200),
            registry=self.registry,
        )
        self.gauge("worker_ready", "Listener connected and scheduler accepting jobs.").set_function(
            lambda: int(worker.ready.is_set() and not worker.stopping.is_set())
        )
        active = self.gauge("worker_active", "Occupied worker slots.", ("lane",))
        capacity = self.gauge("worker_capacity", "Configured worker slots.", ("lane",))
        for lane, slots in worker.slots.items():
            capacity.labels(lane.kind).set(slots)
            active.labels(lane.kind).set_function(lambda lane=lane: worker.occupied(lane))
        self.pending = self.gauge("queue_due", "Hosted jobs due now.", ("lane",))
        self.expired = self.gauge("queue_expired", "Hosted jobs awaiting lease recovery.", ("lane",))
        self.age = self.gauge("queue_oldest_seconds", "Age of the oldest due job.", ("lane",))
        self.paused = self.gauge("spending_paused", "New hosted spending is paused.")
        self.receipts = self.gauge("unsettled_dispatches", "Unsettled dispatches older than one hour.")

    def observe(self, job, result, elapsed):
        lane = job["kind"]
        outcome = result["status"] if result else "released"
        self.terminal.labels(lane, outcome).inc()
        self.wait.labels(lane).observe(max(0, (job["claimed_at"] - job["available_at"]).total_seconds()))
        self.duration.labels(lane).observe(elapsed)

    def refresh(self):
        # The same fleet-wide values appear on all worker targets. Aggregate with max.
        with self.database.read_transaction() as tx:
            for row in query(tx, _pending(COMMANDS) + " UNION ALL " + _pending(AUDITIONS)).mappings():
                self.pending.labels(row["lane"]).set(row["due"])
                self.expired.labels(row["lane"]).set(row["expired"])
                self.age.labels(row["lane"]).set(row["age"])
            totals = one(
                tx,
                """SELECT NOT enabled AS paused,
                (SELECT count(*) FROM web_provider_dispatches WHERE amount_usd IS NULL
                 AND created_at < now() - interval '1 hour') AS unsettled
                FROM web_spend_control WHERE singleton""",
            )
        self.paused.set(int(totals["paused"]))
        self.receipts.set(totals["unsettled"])
