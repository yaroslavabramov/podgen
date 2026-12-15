"""Compare retained evidence and per-turn billing facts across two private exports."""

import json
from uuid import UUID


def _read(path):
    return json.loads(path.read_bytes())


def _writing(root):
    return root / "writing" / _read(root / "status.json")["writing_run_id"]


def _evidence(writing):
    yield "inputs", _read(writing / "inputs.json")
    for path in sorted(writing.glob("*-review*.json")):
        review = _read(path)
        audit = review.get("reading_audit", {})
        yield (
            path.name,
            dict(
                output=review["output"],
                evidence=audit.get("resolved_evidence"),
                sources=audit.get("binding", {}).get("source_snapshots"),
            ),
        )


def _canonical_ids(values):
    # Fresh admissions allocate new UUIDs. Preserve equality across every path,
    # including repeated appearances of the same source in later reading rounds.
    names = {}

    def convert(value):
        if isinstance(value, list):
            return [convert(v) for v in value]
        if not isinstance(value, dict):
            return value
        result = {}
        for key, child in sorted(value.items()):
            if key in ("revision_id", "artifact_id", "record_id") and isinstance(child, str):
                result[key] = names.setdefault(UUID(child), len(names))
            else:
                result[key] = convert(child)
        return result

    return {key: convert(value) for key, value in values}


def _charges(root, writing):
    run = _read(writing / "run.json")
    research = root / "research" / _read(root / "status.json")["research"]["run_id"]
    result = _read(research / "result.json")
    archive = writing / "archive"
    return dict(
        writing={k: run[k] for k in ("input_tokens", "output_tokens_known", "unknown_usage_invocations")},
        reserved=_read(writing / "review-outcome.json")["token_usage_or_reservation"],
        research={k: result[k] for k in ("usage", "cost_basis", "cost_usd")},
        counts={
            str(path.relative_to(archive)): _read(path)
            for kind in ("source_context_count", "count_response")
            for path in archive.rglob(f"*-{kind}-response_blob.json")
        },
        turns={
            str(path.relative_to(archive)): _read(path).get("usage")
            for path in archive.rglob("*-provider_response-response_blob.json")
        },
    )


def compare(original, replay):
    before, after = _writing(original), _writing(replay)
    evidence = _canonical_ids(_evidence(before))
    current = _canonical_ids(_evidence(after))
    if evidence != current:
        keys = [k for k in evidence.keys() | current.keys() if evidence.get(k) != current.get(k)]
        raise AssertionError(("Evidence changed", sorted(keys)))
    charges = _charges(original, before)
    if not charges["turns"] or not charges["counts"] or charges != _charges(replay, after):
        raise AssertionError("Provider usage or reservations changed")
    return dict(
        same_evidence=True,
        same_charge_facts=True,
        document_count=len(evidence["inputs"]["documents"]),
        generation_receipts=len(charges["turns"]),
        count_receipts=len(charges["counts"]),
    )
