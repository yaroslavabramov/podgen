"""Hosted processes emit stable event names, never interpolated diagnostics."""

import json
import logging
from enum import StrEnum


class Diagnostic(StrEnum):
    DATABASE_UNAVAILABLE = "database_unavailable"
    REQUEST_FAILED = "request_failed error=%s"
    METRICS_UNAVAILABLE = "Worker metrics unavailable (%s)"
    SETTLEMENT_FAILED = "Job settlement failed (%s)"
    LEASE_LOST = "Worker no longer owns %d lease(s)"
    WORKER_DATABASE_UNAVAILABLE = "Worker database unavailable (%s)"
    AVAILABILITY_DISCONNECTED = "Worker availability session disconnected (%s)"
    EXECUTION_FAILED = "Job execution failed (%s)"


class SafeFormatter(logging.Formatter):
    def format(self, record):
        event = dict(level=record.levelname, component=record.name.split(".")[0])
        if isinstance(record.msg, Diagnostic):
            event["event"] = record.msg.name.lower()
        else:
            event["event"] = "service_diagnostic"
            event["source"] = f"{record.module}:{record.lineno}"
        if record.exc_info:
            event["error"] = record.exc_info[0].__name__
        return json.dumps(event, separators=(",", ":"))
