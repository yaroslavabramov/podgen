"""Carry earlier read receipts into a recheck in full, deduplicated by their exact content."""

from copy import deepcopy

from podgen.domain.canonical import digest

from .evidence import validate_retained
from .reference_text import alias_number


def project(previous, materials, snapshot_index, *, previous_max=None):
    maximum = previous_max or 0
    refs, retained, receipts = {}, {}, {}
    if previous_max is not None:
        for key, value in previous.items():
            scope, _, name = key.partition(":")
            number = alias_number(name)
            if scope == "previous" and number:
                maximum = max(maximum, number)
                receipts.setdefault(digest(value), name)
    for key, value in previous.items():
        validate_retained(value, materials, snapshot_index)
        proof = digest(value)
        alias = receipts.get(proof)
        if previous_max is not None and key.startswith("previous:H"):
            alias = key.partition(":")[2]
        if alias is None:
            maximum += 1
            alias = f"H{maximum}"
        if alias not in retained:
            retained[alias] = deepcopy(value)
            receipts.setdefault(proof, alias)
        refs[key] = dict(from_review="previous", evidence_id=alias)
    return refs, retained
