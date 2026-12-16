"""Private process probes. This listener is never mounted on the browser API."""

from contextlib import contextmanager
from threading import Event, Thread

import uvicorn
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy.exc import SQLAlchemyError
from starlette.applications import Starlette
from starlette.responses import Response
from starlette.routing import Route

from podgen.persistence.database import one


def responsive(app):
    loop = app.state.loop
    if not loop or not loop.is_running():
        return False
    pulse = Event()
    try:
        loop.call_soon_threadsafe(pulse.set)
    except RuntimeError:
        return False
    return pulse.wait(1)


def database_ready(database):
    # Reject incompatible releases before accepting work. A paused provider is healthy.
    with database.read_transaction() as tx:
        return (
            one(
                tx,
                """
            SELECT 1 FROM web_spend_control WHERE singleton
            AND (SELECT array_agg(version_num::text) FROM alembic_version) = ARRAY['0060_object_retirement']
            AND has_table_privilege(to_regclass('retired_object_versions'),'SELECT')
            AND has_table_privilege(to_regclass('execution_input_points'),'SELECT')
            AND has_table_privilege(to_regclass('execution_series_resources'),'SELECT')
            AND has_table_privilege(to_regclass('web_generation_requests'),'SELECT')
            AND has_table_privilege(to_regclass('web_commands'),'UPDATE')
            AND has_table_privilege(to_regclass('web_auditions'),'UPDATE')
            AND CASE CAST(:service AS text)
                WHEN 'worker' THEN has_table_privilege(to_regclass('procrastinate_jobs'),'UPDATE')
                  AND has_table_privilege(to_regclass('procrastinate_workers'),'INSERT')
                  AND has_table_privilege(to_regclass('web_generation_requests'),'INSERT')
                WHEN 'api' THEN has_table_privilege(to_regclass('web_commands'),'INSERT')
                  AND has_table_privilege(to_regclass('web_auditions'),'INSERT')
                ELSE true
            END
        """,
                service=database.service,
            )
            is not None
        )


def application(metrics, *, alive, ready):
    def live(request):
        return Response(status_code=200 if alive() else 503)

    def available(request):
        try:
            ok = alive() and ready() and database_ready(metrics.database)
        except SQLAlchemyError:
            ok = False
        return Response(status_code=200 if ok else 503)

    def scrape(request):
        try:
            metrics.refresh()
        except SQLAlchemyError:
            return Response(status_code=503)
        return Response(generate_latest(metrics.registry), headers={"Content-Type": CONTENT_TYPE_LATEST})

    return Starlette(
        routes=[
            Route("/livez", live),
            Route("/readyz", available),
            Route("/metrics", scrape),
        ]
    )


@contextmanager
def listen(app, host, port):
    """Separate event loop so a blocked scheduler or API can fail health probes."""
    config = uvicorn.Config(
        app,
        host=host,
        port=port,
        log_config=None,
        access_log=False,
        lifespan="off",
        proxy_headers=False,
        limit_concurrency=8,
        timeout_keep_alive=2,
        timeout_graceful_shutdown=3,
        server_header=False,
    )
    server = uvicorn.Server(config)
    with config.bind_socket() as listener:
        # Keep the port bound for the lifetime of this process only.
        listener.listen(16)
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True, name="podgen-status")
        thread.start()
        try:
            yield listener.getsockname()[1]
        finally:
            server.should_exit = True
            thread.join(5)
