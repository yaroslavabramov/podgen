"""Invocation-owned accounting of committed physical turns; no permission cache."""

from . import model_turns


class TurnLedger:
    def __init__(self, journal, root, output_limit, *, first=False):
        self.output_limit = output_limit
        self.rows = {} if first else {row["turn_index"]: row for row in model_turns.rows(journal, root)}
        self.prefix = [(0, 0)]
        self.prefix_end = 0
        self.totals = dict(input=0, output=0, known_output=0, unknown=0)
        for row in self.rows.values():
            if model_turns.charged(row):
                self._add(row, 1)

    def _add(self, row, sign):
        totals = self.totals
        totals["input"] += sign * (row["input_tokens"] or 0)
        totals["output"] += sign * (
            self.output_limit if row["output_tokens"] is None else row["output_tokens"]
        )
        totals["known_output"] += sign * (row["output_tokens"] or 0)
        totals["unknown"] += sign * (row["output_tokens"] is None)

    def committed(self, row):
        index = row["turn_index"]
        previous = self.rows.get(index)
        was_charged = previous is not None and model_turns.charged(previous)
        if was_charged:
            self._add(previous, -1)
        self.rows[index] = dict(row)
        self.prefix_end = min(self.prefix_end, index)
        del self.prefix[self.prefix_end + 1 :]
        if model_turns.charged(row):
            self._add(row, 1)

    def before(self, index):
        while self.prefix_end < index:
            row = self.rows.get(self.prefix_end, {})
            if not model_turns.charged(row):
                row = {}
            previous = self.prefix[-1]
            self.prefix.append(
                (
                    previous[0] + (row.get("input_tokens") or 0),
                    previous[1]
                    + (self.output_limit if row.get("output_tokens") is None else row["output_tokens"])
                    if row
                    else previous[1],
                )
            )
            self.prefix_end += 1
        return dict(input=self.prefix[index][0], output=self.prefix[index][1])

    def usage(self):
        return dict(self.totals, unknown=bool(self.totals["unknown"]))
