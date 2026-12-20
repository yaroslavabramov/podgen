"""Keep one editable script. Reveal the length assignment only after required repairs."""

from podgen.writing.duration_views import word_count

from .document import CHANGES, TOOLS, ScriptDocument

FINISH = "finish_edits"
RECEIPTS = CHANGES | {FINISH}
SESSION_TOOLS = TOOLS | {FINISH}


def offered_tools(operation):
    return SESSION_TOOLS if operation.get("phase") == "repair" else TOOLS


class RevisionSession:
    def __init__(self, script, *, minimum=None, timing_only=False, expansion_assignment=None):
        self.document = ScriptDocument(script)
        self.minimum = minimum
        self.repair_pending = minimum is not None and not timing_only
        self.expansion_assignment = expansion_assignment
        self.handoff_turn = None
        self.expansion_turn = None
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
        if name == FINISH:
            if not self.repair_pending and self.handoff_turn is None:
                return dict(error="unknown_script_tool", version=self.version)
            if arguments["version"] != self.version:
                return dict(error="script_edit_version_mismatch", version=self.version)
            if self.repair_pending:
                if self.script() == self.original:
                    return dict(error="revision_is_noop", version=self.version)
                self.repair_pending = False
                self.handoff_turn = turn
                if self.remaining():
                    self.expansion_turn = turn + 1
            return dict(version=self.version, words_missing=self.remaining())
        if self.handoff_turn == turn and name in CHANGES:
            return dict(error="wait_for_finish_edits_result", version=self.version)
        result = self.document.execute(name, arguments)
        if self.minimum is None:
            result["word_count"] = word_count(self.script())
        elif not self.repair_pending:
            result["words_missing"] = self.remaining()
        return result

    def replay(self, receipts):
        for data in receipts:
            if data["name"] in RECEIPTS and "error" not in data["result"]:
                result = self.execute(data["name"], data["arguments"], turn=data["turn_index"])
                if result != data["result"]:
                    raise ValueError("script_edit_replay_mismatch")
