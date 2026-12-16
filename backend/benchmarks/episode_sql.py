"""Client SQL attribution for a single offline episode, with optional server counters."""

import hashlib
import re
import sys
from collections import Counter, defaultdict
from contextlib import contextmanager

from offline_episode_replay.pool_probe import pool_traffic
from sqlalchemy import event

_WRITE = re.compile(r"\b(?:INSERT INTO|DELETE FROM|UPDATE \w+ SET)\b", re.I)


def _stack():
    frames = []
    frame = sys._getframe(2)
    while frame is not None:
        filename = frame.f_code.co_filename
        if "/src/podgen/" in filename:
            frames.append(filename.split("/src/podgen/", 1)[1] + ":" + frame.f_code.co_name)
        frame = frame.f_back
    return tuple(reversed(frames))


def _stage(stack):
    for frame in stack:
        if frame in {
            "episodes/production/service.py:_writing",
            "episodes/production/service.py:_research",
            "episodes/production/service.py:_materials",
            "episodes/production/audio.py:render",
        }:
            return frame.partition(":")[2].lstrip("_")
    return "other"


class EpisodeSQL:
    def __init__(self, measurement, *, server=False):
        self.measurement = measurement
        self.engine = measurement.database.engine
        self.sites = Counter()
        self.starts = Counter()
        self.repeats = Counter()
        self.metrics = defaultdict(Counter)
        self.current = "other"
        self.server = None
        if server:
            from offline_episode_replay.server_probe import ServerProbe

            self.server = ServerProbe(self.engine.url)

    def _begin(self, conn):
        self.metrics[self.current]["transactions"] += 1
        if conn.get_execution_options().get("isolation_level") == "AUTOCOMMIT":
            self.metrics[self.current]["autocommit_connections"] += 1
        conn.info["probe_first"] = True
        conn.info["probe_reads"] = set()

    def _observe(self, connection, cursor, statement, parameters, context, many):
        stack = _stack()
        sql = " ".join(statement.split())
        self.sites[(stack, sql)] += 1
        metrics = self.metrics[self.current]
        if connection.info.pop("probe_first", False):
            self.starts[(stack, sql)] += 1
        metrics[_stage(stack)] += 1
        if sql.startswith("SELECT ") or (sql.startswith("WITH ") and not _WRITE.search(sql)):
            seen = connection.info["probe_reads"]
            key = hashlib.sha256(repr((sql, parameters)).encode()).digest()
            if key in seen:
                metrics["repeated_reads"] += 1
                self.repeats[(stack, sql)] += 1
            seen.add(key)
        elif (
            "UPDATE execution_input_points SET active=false " in sql
            or "DELETE FROM execution_input_resources " in sql
        ):
            metrics["expansion_replacements"] += 1
        elif "INSERT INTO execution_entries " in sql:
            metrics["checkpoints"] += 1

    @contextmanager
    def phase(self, name):
        if self.server:
            before = self.server.snapshot()
        previous, self.current = self.current, name
        try:
            with self.measurement.phase(name):
                yield
        finally:
            self.current = previous
        if self.server:
            self.server.finish_phase(name, before)

    @contextmanager
    def collect(self):
        event.listen(self.engine, "begin", self._begin)
        event.listen(self.engine, "before_cursor_execute", self._observe)
        try:
            with pool_traffic(self.engine, lambda: self.metrics[self.current]):
                yield
        finally:
            event.remove(self.engine, "before_cursor_execute", self._observe)
            event.remove(self.engine, "begin", self._begin)
            if self.server:
                self.server.close()

    def report(self):
        output = self.measurement.snapshot()
        output["sql_by_phase"] = dict(self.metrics)
        output["sql_sites"] = [
            dict(
                stack=list(stack),
                sql=sql,
                calls=n,
                starts=self.starts[stack, sql],
                repeats=self.repeats[stack, sql],
            )
            for (stack, sql), n in self.sites.most_common()
        ]
        if self.server:
            output["server_sql"] = self.server.report()
        return output
