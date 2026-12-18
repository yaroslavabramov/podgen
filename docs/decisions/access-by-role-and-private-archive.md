# Access is a project role plus a private archive

Status: accepted, 2026-12-18

Context. Reads walked every referenced record and file, rechecked source
withdrawals, evaluator-only bytes and a separate generation purpose, and cached
those decisions per snapshot. No product path ever withdrew a source.

Decision. Roles are owner, editor, viewer and operator. Reading a record checks
the caller's role in its project; private records (provider requests and
responses, reference scripts) need owner or operator; a catalog artifact is
readable from another project while its publication is active. Each referenced
record is checked when it is read. Dependencies of a run are collected by one
recursive query (`persistence/dependencies.py`), separately from access.

Consequences. There are no source withdrawals, evaluator audience or generation
purpose (migrations 0077, 0078). Revoking a catalog publication hides the
artifact itself, not records that already reference it. Reference answers for
experiments must simply not be passed to generation.
