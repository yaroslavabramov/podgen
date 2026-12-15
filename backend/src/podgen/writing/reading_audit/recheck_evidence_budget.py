"""Version the bound on retained evidence text sent to a factual recheck."""

from podgen.domain.errors import ContractError

KEY = "reading_audit_recheck_evidence"
# Full text of readable previous evidence is sent within this many characters, most
# contested decisions first; the rest, and every repeat of one passage, goes as an exact
# read_source range. Before this version every passage behind a decision under review
# was sent in full, so a thorough first reading could make the recheck exceed the window.
VERSION = "bounded-recheck-evidence/1"
BUDGET_CHARS = 60_000


def from_manifest(manifest):
    value = (manifest or {}).get(KEY)
    if value not in (None, VERSION):
        raise ContractError("unsupported_reading_audit_recheck_evidence")
    return value
