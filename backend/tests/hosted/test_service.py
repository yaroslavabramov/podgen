import json
import logging
from contextlib import ExitStack
from http.client import HTTPConnection

import pytest
from starlette.testclient import TestClient

from podgen.domain.errors import ContractError
from podgen.persistence.database import Database
from podgen.web.diagnostics import Diagnostic
from podgen.web.service import runtime, status
from podgen.web.service.metrics import WorkerMetrics
from podgen.web.worker import Worker
from tests.support.delivery import DeliveryDriver

from .browser import client, login, prefix


def test_private_probe_sees_api_loop_without_disclosing_credentials(platform, issuer):
    app = status.application(
        platform.state.metrics, alive=lambda: status.responsive(platform), ready=lambda: True
    )
    with client(platform) as browser, status.listen(app, "127.0.0.1", 0) as port:
        session = login(browser, issuer)
        root = prefix(session)
        assert browser.get(root + "/session").status_code == 200
        http = HTTPConnection("127.0.0.1", port, timeout=4)
        try:
            for path in ("/livez", "/readyz", "/metrics"):
                assert browser.get(path).status_code == 404
                http.request("GET", path)
                result = http.getresponse()
                data = result.read().decode()
                assert result.status == 200
                if path == "/metrics":
                    assert all(
                        v not in data
                        for v in (session["account_id"], root, session["csrf_token"], "__Host-podgen")
                    )
                    assert "podgen_http_responses_total" in data
                    assert 'operation="workspace_session"' in data
                    assert "podgen_database_pool_limit 12.0" in data
        finally:
            http.close()
    assert not status.responsive(platform)


def test_worker_liveness_and_readiness_have_separate_states(database):
    q = DeliveryDriver(database, None)
    worker = Worker(q)
    metrics = WorkerMetrics(worker)
    checks = status.application(
        metrics, alive=lambda: not worker.stopping.is_set(), ready=worker.ready.is_set
    )
    try:
        with TestClient(checks) as probe:
            assert probe.get("/livez").status_code == 200
            assert probe.get("/readyz").status_code == 503
            worker.ready.set()
            assert probe.get("/readyz").status_code == 200
            sample = probe.get("/metrics")
            assert sample.status_code == 200 and 'podgen_queue_due{lane="command"}' in sample.text
            worker.stop()
            assert probe.get("/readyz").status_code == 503
    finally:
        metrics.close()


def test_worker_counts_failed_checkouts_even_when_probe_handles_timeout(database):
    limited = Database.for_service(database.engine.url, "worker", connections=1)
    worker = Worker(DeliveryDriver(limited, None))
    metrics = WorkerMetrics(worker)
    checks = status.application(metrics, alive=lambda: True, ready=lambda: True)
    try:
        with TestClient(checks) as probe:
            with limited.engine.connect():
                assert probe.get("/readyz").status_code == 503
                assert metrics.registry.get_sample_value("podgen_database_statements_total") == 0
            assert probe.get("/readyz").status_code == 200
            assert metrics.registry.get_sample_value("podgen_database_timeouts_total") == 1
    finally:
        metrics.close()
        limited.engine.dispose()


def test_api_pool_exhaustion_counts_once_across_checkout_and_http_handler(platform, issuer):
    database = platform.state.database
    with client(platform) as browser:
        session = login(browser, issuer)
        path = prefix(session) + "/session"
        with ExitStack() as active:
            for _ in range(database.connection_limit):
                active.enter_context(database.engine.connect())
            rejected = browser.get(path)
            assert rejected.status_code == 503 and rejected.json()["code"] == "database_unavailable"
        assert browser.get(path).status_code == 200
        assert platform.state.metrics.registry.get_sample_value("podgen_database_timeouts_total") == 1


def test_startup_and_service_logs_hide_provider_and_database_messages():
    with pytest.raises(SystemExit) as rejected, runtime.command_guard("service startup"):
        raise ValueError("private database URL")
    assert "private" not in str(rejected.value)
    record = logging.LogRecord(
        "botocore.hooks", logging.WARNING, __file__, 1, "callback?code=%s", ("private-access-key",), None
    )
    formatted = runtime.SafeFormatter().format(record)
    assert "private" not in formatted and "code" not in formatted
    assert json.loads(formatted)["component"] == "botocore"
    record.name = "podgen.web.jobs.runner"
    record.msg = "privateBearerCredential"
    assert "private" not in runtime.SafeFormatter().format(record)
    record.msg = Diagnostic.EXECUTION_FAILED
    record.args = ("SensitiveProviderError",)
    event = runtime.SafeFormatter().format(record)
    assert "Sensitive" not in event and json.loads(event)["event"] == "execution_failed"


def test_diagnostic_identifies_the_failing_call_without_rendering_the_exception():
    from podgen.web.limits import _positive

    try:
        _positive("private database URL")
    except ArithmeticError as error:
        record = logging.LogRecord(
            "podgen.web",
            logging.ERROR,
            __file__,
            1,
            Diagnostic.REQUEST_FAILED,
            (),
            (type(error), error, error.__traceback__),
        )
    data = json.loads(runtime.SafeFormatter().format(record))
    assert data["error"] == "InvalidOperation"
    assert data["source"].startswith("podgen.web.limits:")
    assert "private" not in json.dumps(data)


def test_hosted_tls_headers_only_from_explicit_proxies():
    assert runtime.trusted_proxy("127.0.0.1, 192.0.2.0/24") == "127.0.0.1,192.0.2.0/24"
    for value in ("", "*", "0.0.0.0/0", "::/0", "invalid"):
        with pytest.raises(ContractError):
            runtime.trusted_proxy(value)


def test_worker_declines_paid_capacity_without_search_assets(monkeypatch, tmp_path):
    from podgen.web_worker_cli import prepare_search

    monkeypatch.setenv("PODGEN_SEARCH_CACHE", str(tmp_path))
    with pytest.raises(ContractError, match="hosted_search_models_unavailable"):
        prepare_search()
    assert not any(tmp_path.iterdir())
