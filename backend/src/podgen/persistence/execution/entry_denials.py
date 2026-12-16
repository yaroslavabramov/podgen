"""Live privacy checks for execution_entries e selected by the caller."""

# Drive lookups from the selected entry and all its hashes, even when another
# entry first stored those bytes. OFFSET 0 prevents a generic plan from building
# an unbounded hash table of other entries' denials.
ENTRY_DENIED = """
 EXISTS(SELECT 1 FROM execution_entry_denials d
   WHERE d.project_id=e.project_id AND d.entry_id=e.entry_id OFFSET 0)
 OR EXISTS(SELECT 1 FROM blob_access_revocations v
   WHERE v.project_id=e.project_id AND v.sha256=ANY(e.owned_hashes) OFFSET 0)
"""


def selected_entries_denied(selector):
    """Avoid opening an attempt's history at all when no privacy facts exist."""
    return f"""CASE WHEN
      (SELECT entry_id FROM execution_entry_denials WHERE project_id=:p ORDER BY entry_id LIMIT 1) IS NOT NULL
      OR (SELECT sha256 FROM blob_access_revocations WHERE project_id=:p ORDER BY sha256 LIMIT 1) IS NOT NULL
      THEN EXISTS(SELECT 1 FROM execution_entries e
        WHERE e.project_id=:p AND ({selector}) AND ({ENTRY_DENIED}))
      ELSE false END"""
