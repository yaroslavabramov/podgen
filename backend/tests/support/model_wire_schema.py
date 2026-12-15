"""Shared model wire schema test inputs and helpers."""


def assert_reference_nodes(schema):
    if isinstance(schema, dict):
        if "$ref" in schema:
            assert set(schema) == {"$ref"}, schema
        for value in schema.values():
            assert_reference_nodes(value)
    elif isinstance(schema, list):
        for value in schema:
            assert_reference_nodes(value)
