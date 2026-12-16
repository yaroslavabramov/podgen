"""Publish each bounded batch in a single PostgreSQL statement."""

from itertools import batched

from sqlalchemy import JSON, Text, cast, column, literal, literal_column
from sqlalchemy import table as sql_table
from sqlalchemy.dialects.postgresql import insert


def insert_rows(tx, table, rows, *, json_columns=(), on_conflict=False, returning=False):
    if not rows:
        return
    names = rows[0].keys()
    if any(row.keys() != names for row in rows):
        raise ValueError("inconsistent_batch_columns")
    target = sql_table(table, *(column(name) for name in names))
    statement = insert(target)
    if on_conflict:
        statement = statement.on_conflict_do_nothing()
    if returning:
        statement = statement.returning(literal_column("*"))
    collected = []
    for batch in batched(rows, 64):
        # These columns carry canonical JSON text. Binding them as Python
        # JSON values would encode the same document twice.
        if json_columns:
            batch = [
                {**row, **{key: cast(literal(row[key], Text), JSON) for key in json_columns}} for row in batch
            ]
        result = tx.execute(statement.values(list(batch)))
        if returning:
            collected.extend(result.mappings())
    return collected if returning else None
