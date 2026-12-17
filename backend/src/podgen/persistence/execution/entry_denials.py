"""An explicit withdrawal affects entries that used the withdrawn source."""

ENTRY_DENIED = """EXISTS(SELECT FROM execution_entry_denials d
   WHERE d.project_id=e.project_id AND d.entry_id=e.entry_id)"""


def selected_entries_denied(selector):
    return f"""EXISTS(SELECT FROM execution_entry_denials d
      JOIN execution_entries e USING(project_id,entry_id)
      WHERE d.project_id=:p AND ({selector}))"""
