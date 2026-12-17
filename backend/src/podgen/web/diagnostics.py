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

    def log(self, logger, level, error):
        fields = _location(type(error), error.__traceback__)
        logger.log(
            level,
            "%s %s %s",
            self,
            fields["error"],
            fields.get("source", ""),
            extra=dict(diagnostic=self, location=fields),
            stacklevel=2,
        )


def _location(error, trace):
    fields = dict(error=error.__name__)
    while trace:
        module = trace.tb_frame.f_globals.get("__name__", "")
        if module.startswith("podgen."):
            fields["source"] = f"{module}:{trace.tb_lineno}"
        trace = trace.tb_next
    return fields


class SafeFormatter(logging.Formatter):
    def format(self, record):
        event = dict(level=record.levelname, component=record.name.split(".")[0])
        diagnostic = getattr(record, "diagnostic", record.msg)
        if isinstance(diagnostic, Diagnostic):
            event["event"] = diagnostic.value
            if getattr(record, "diagnostic", None) is diagnostic:
                event.update(record.location)
        else:
            event["event"] = "service_diagnostic"
            event["source"] = f"{record.module}:{record.lineno}"
        if record.exc_info and record.exc_info[0]:
            event.update(_location(record.exc_info[0], record.exc_info[2]))
        return json.dumps(event, separators=(",", ":"))
