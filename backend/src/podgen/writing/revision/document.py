"""A private script per revision. Indices identify speech even after moves and insertions."""

from podgen.domain.canonical import digest
from podgen.writing.roles import WriteOutput

from .buffers import deletion_buffer, replacement_separator_check

CHANGES = frozenset({"replace_text", "delete_text", "insert_text", "move_text"})
TOOLS = CHANGES | {"read_script"}


class ScriptDocument:
    def __init__(self, script):
        self.rows = {i: dict(row) for i, row in enumerate(script["utterances"])}
        self.order = list(self.rows)
        self.next_index = len(self.order)
        self.base_hash = digest(script)
        self.edit_calls = []
        self.speakers = {row["speaker"] for row in self.rows.values()}

    @property
    def version(self):
        return len(self.edit_calls)

    def script(self):
        return dict(utterances=[dict(self.rows[i]) for i in self.order])

    def replay(self, receipts):
        """Reconstruct only committed changes, checking each saved result."""
        for data in receipts:
            if data["name"] in CHANGES and "error" not in data["result"]:
                if (
                    self.execute(data["name"], data["arguments"], call_index=data["call_index"])
                    != data["result"]
                ):
                    raise ValueError("script_edit_replay_mismatch")

    def _position(self, index):
        if index not in self.rows:
            raise ValueError("unknown_utterance_index")
        return self.order.index(index)

    def _before(self, index):
        return len(self.order) if index is None else self._position(index)

    def _range(self, first, last):
        start = self._position(first) if first is not None else 0
        stop = self._position(last) + 1 if last is not None else len(self.order)
        if start >= stop:
            raise ValueError("invalid_script_range")
        return start, stop

    def read(self, first_index=None, last_index=None):
        start, stop = self._range(first_index, last_index)
        return dict(utterances=[dict(index=i, **self.rows[i]) for i in self.order[start:stop]])

    def _move(self, first_index, last_index, before_index):
        start, stop = self._range(first_index, last_index)
        dest = self._before(before_index)
        if start <= dest <= stop:
            raise ValueError("invalid_move_destination")
        moved = self.order[start:stop]
        del self.order[start:stop]
        if dest > stop:
            dest -= len(moved)
        self.order[dest:dest] = moved
        return dict(moved=moved)

    def _insert(self, before_index, utterances):
        dest = self._before(before_index)
        if any(row["speaker"] not in self.speakers for row in utterances):
            raise ValueError("speaker_labels_mismatch")
        try:
            rows = WriteOutput(utterances=utterances).model_dump()["utterances"]
        except ValueError:
            raise ValueError("invalid_utterances") from None
        keys = list(range(self.next_index, self.next_index + len(rows)))
        self.order[dest:dest] = keys
        self.rows.update(zip(keys, rows, strict=True))
        self.next_index += len(keys)
        return dict(inserted=keys)

    def _edit(self, index, quote, replacement=None):
        self._position(index)
        row = self.rows[index]
        text = row["text"]
        if quote is None:
            quote = text
        start = text.find(quote)
        if not quote.strip() or start < 0:
            raise ValueError("revision_target_quote_mismatch")
        if text.find(quote, start + 1) != -1:
            raise ValueError("revision_target_quote_ambiguous")
        end = start + len(quote)
        if replacement is None:
            span = deletion_buffer(text, start, end)
            changed = text[: span["start"]] + text[span["end"] :]
        else:
            if not replacement.strip() or replacement == quote:
                raise ValueError("invalid_replacement")
            replacement_separator_check(text, start, end, replacement)
            changed = text[:start] + replacement + text[end:]
        if changed:
            self.rows[index] = dict(row, text=changed)
            return dict(updated=index)
        if len(self.order) == 1:
            raise ValueError("cannot_remove_entire_script")
        self.order.remove(index)
        del self.rows[index]
        return dict(deleted=index)

    def execute(self, name, arguments, *, call_index):
        """Arguments have passed the pinned tool schema. A rejected operation changes nothing."""
        action = {
            "replace_text": self._edit,
            "delete_text": self._edit,
            "move_text": self._move,
            "insert_text": self._insert,
            "read_script": self.read,
        }[name]
        try:
            result = action(**arguments)
        except ValueError as error:
            result = dict(error=str(error))
        else:
            if name in CHANGES:
                self.edit_calls.append(call_index)
        return dict(result, version=self.version)
