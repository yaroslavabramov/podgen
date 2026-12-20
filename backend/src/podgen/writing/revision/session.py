"""Keep required repairs and optional new material on opposite sides of a saved version."""

from podgen.writing.duration_views import word_count

from .document import CHANGES, TOOLS, ScriptDocument

FINISH = "finish_edits"
RECEIPTS = CHANGES | {FINISH}
SESSION_TOOLS = TOOLS | {FINISH}
EXPANSION_TOOLS = {"read_script", "insert_text"}


def offered_tools(operation):
    if operation.get("phase") == "expand":
        return EXPANSION_TOOLS
    if operation.get("phase") == "repair":
        return SESSION_TOOLS
    return TOOLS


class RevisionSession:
    def __init__(self, script, *, minimum=None, timing_only=False, expansion_assignment=None):
        self.document = ScriptDocument(script)
        self.minimum = minimum
        self.repair_pending = minimum is not None and not timing_only
        self.expansion_assignment = expansion_assignment
        self.closed_turn = None
        self.original = script

    @property
    def version(self):
        return self.document.version

    def script(self):
        return self.document.script()

    def remaining(self):
        return max(0, self.minimum - word_count(self.script()))

    def feedback(self, name, result):
        """Project the pinned assignment on live and resumed turns. Receipts store only the decision."""
        if name == FINISH and result.get("words_missing"):
            return dict(result, assignment=self.expansion_assignment)
        return result

    def continuation(self):
        if self.minimum is None or self.repair_pending:
            return None
        return self.feedback(FINISH, dict(version=self.version, words_missing=self.remaining()))

    def execute(self, name, arguments, *, turn):
        if self.minimum is not None and not self.repair_pending:
            return self._expand(name, arguments, turn)
        if name == FINISH:
            if not self.repair_pending:
                return dict(error="repairs_closed", version=self.version)
            if arguments["version"] != self.version:
                return dict(error="script_edit_version_mismatch", version=self.version)
            if self.script() == self.original:
                return dict(error="revision_is_noop", version=self.version)
            self.repair_pending = False
            self.closed_turn = turn
            return dict(version=self.version, words_missing=self.remaining())
        result = self.document.execute(name, arguments)
        if self.minimum is None:
            result["word_count"] = word_count(self.script())
        return result

    def _expand(self, name, arguments, turn):
        missing = self.remaining()
        if name == FINISH:
            return dict(error="repairs_closed", version=self.version, words_missing=missing)
        if name in CHANGES and (self.closed_turn == turn or name != "insert_text" or not missing):
            return dict(error="script_edit_not_permitted", version=self.version, words_missing=missing)
        result = self.document.execute(name, arguments)
        return dict(result, words_missing=self.remaining() if "inserted" in result else missing)

    def replay(self, receipts):
        for data in receipts:
            if data["name"] in RECEIPTS and "error" not in data["result"]:
                result = self.execute(data["name"], data["arguments"], turn=data["turn_index"])
                if result != data["result"]:
                    raise ValueError("script_edit_replay_mismatch")
