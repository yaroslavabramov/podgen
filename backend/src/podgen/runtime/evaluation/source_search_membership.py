"""Bind run-local S labels and authorization dependencies to reusable document data."""

from podgen.domain.errors import Conflict
from podgen.persistence.database import query

WHERE = "project_id=:p AND shared_input_record_id=:r AND profile_sha256=:h"


def register_dependencies(index, tx, hashes):
    missing = hashes - index.registered_dependencies
    if missing:
        query(
            tx,
            "INSERT INTO source_search_scope_dependencies SELECT :p,:r,sha FROM unnest(CAST(:hashes AS text[])) AS h(sha) ON CONFLICT DO NOTHING",
            p=index.params["p"],
            r=index.params["r"],
            hashes=sorted(missing),
        )


def bind(index, tx, keys, *, expected=None):
    """Insert completed bindings together and verify any pre-existing labels."""
    inserted = set()
    if keys:
        inserted.update(
            query(
                tx,
                "INSERT INTO source_search_memberships "
                "SELECT :p,:r,:h,s,k FROM unnest(CAST(:sources AS text[]),CAST(:keys AS text[])) AS v(s,k) "
                "ON CONFLICT DO NOTHING RETURNING source_id",
                **index.params,
                sources=list(keys),
                keys=list(keys.values()),
            ).scalars()
        )
    verify_bindings(index, tx, keys, inserted, expected=expected)


def verify_bindings(index, tx, keys, inserted, *, expected=None):
    """After ON CONFLICT, read every competing binding in a fresh statement."""
    expected = keys if expected is None else expected
    existing = expected.keys() - inserted
    if existing:
        rows = query(
            tx,
            "SELECT source_id,document_key FROM source_search_memberships WHERE "
            + WHERE
            + " AND source_id=ANY(:sources)",
            **index.params,
            sources=list(existing),
        ).mappings()
        found = {row["source_id"]: row["document_key"] for row in rows}
        if keys.keys() - inserted - found.keys() or any(
            expected[source] != key for source, key in found.items()
        ):
            raise Conflict("source_search_document_binding_changed")
