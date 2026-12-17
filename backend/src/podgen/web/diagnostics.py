"""Hosted processes emit stable event names, never interpolated diagnostics."""

import json
import logging
from enum import StrEnum


class Diagnostic(StrEnum):
    DATABASE_UNAVAILABLE = "database_unavailable"
    REQUEST_FAILED = "request_failed"
    METRICS_UNAVAILABLE = "metrics_unavailable"
    AVAILABILITY_DISCONNECTED = "availability_disconnected"
    EXECUTION_FAILED = "execution_failed"


class SafeFormatter(logging.Formatter):
    def format(self, record):
        event = dict(level=record.levelname, component=record.name.split(".")[0])
        if isinstance(record.msg, Diagnostic):
            event["event"] = record.msg.name.lower()
        else:
            event["event"] = "service_diagnostic"
            event["source"] = f"{record.module}:{record.lineno}"
        if record.exc_info and record.exc_info[0]:
            error, _, trace = record.exc_info
            event["error"] = error.__name__
            while trace:
                module = trace.tb_frame.f_globals.get("__name__", "")
                if module.startswith("podgen."):
                    event["source"] = f"{module}:{trace.tb_lineno}"
                trace = trace.tb_next
        return json.dumps(event, separators=(",", ":"))
