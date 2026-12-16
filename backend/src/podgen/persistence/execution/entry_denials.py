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


# Each semantic link names an existing entry by its composite foreign key.
# Seek in that order, then require equality. With sparse planner statistics a
# flat join can scan an entire project's attempts once per link.
LINKED_ENTRY = """
FROM semantic_execution_links l
JOIN LATERAL (
    SELECT project_id,entry_id,run_id,input_set_id,owned_hashes FROM execution_entries
    WHERE project_id=l.project_id AND entry_id>=l.entry_id
    ORDER BY entry_id LIMIT 1
) e ON e.entry_id=l.entry_id
"""


HAS_DENIALS = """
      (SELECT entry_id FROM execution_entry_denials WHERE project_id=:p ORDER BY entry_id LIMIT 1) IS NOT NULL
      OR (SELECT sha256 FROM blob_access_revocations WHERE project_id=:p ORDER BY sha256 LIMIT 1) IS NOT NULL
"""


def selected_entries_denied(selector):
    """Avoid opening an attempt's history at all when no privacy facts exist."""
    return f"""CASE WHEN {HAS_DENIALS}
      THEN EXISTS(SELECT 1 FROM execution_entries e
        WHERE e.project_id=:p AND ({selector}) AND ({ENTRY_DENIED}))
      ELSE false END"""
