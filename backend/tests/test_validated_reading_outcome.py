"""Published scripts and explicit editorial audits."""

import pytest

import podgen.runtime.editorial.outcome as reading_validation
from podgen.persistence.database import one
from tests.support.reading_outcome import native


def test_interrupted_publication_rolls_back_both_result_and_terminal_review(
    repo, scope, producer, monkeypatch
):
    recorded = []
    publish = reading_validation.append_evaluation_batch

    def interrupt(repo, tx, project, records):
        publish(repo, tx, project, records)
        recorded.extend(ref.record_id for ref, _, _ in records)
        raise RuntimeError("after publishing result")

    monkeypatch.setattr(reading_validation, "append_evaluation_batch", interrupt)
    with pytest.raises(RuntimeError, match="after publishing result"):
        native(repo, scope, producer, monkeypatch)
    assert len(recorded) == 2
    with repo.database.read_transaction() as tx:
        assert not one(
            tx,
            "SELECT 1 FROM runtime_records WHERE project_id=:p AND record_id=ANY(:ids)",
            p=scope[0],
            ids=recorded,
        )
