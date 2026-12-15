from uuid import uuid4

from podgen.runtime.evaluation import final_local_repair


class Journal:
    def __init__(self, reviews):
        self.reviews = reviews

    def read(self, ref):
        return dict(output=self.reviews[str(ref.record_id)])


def review(*, findings=(), late=(), scale="none", reason="substantive_missed_issue"):
    return dict(
        findings=[dict(priority=priority) for priority in findings],
        late_findings=[dict(finding_index=index, reason_kind=reason) for index in late],
        revision_scope=dict(scale=scale),
    )


def check(monkeypatch, reader, fact, status="revision_limit_exhausted"):
    ids = {"reader": str(uuid4()), "fact": str(uuid4())}
    outcome = dict(
        status=status,
        reading_refs={k: dict(record_kind="tool_execution", record_id=v) for k, v in ids.items()},
    )
    monkeypatch.setattr(final_local_repair, "read_outcome", lambda journal, run_id: outcome)
    return final_local_repair.eligible(Journal({ids["reader"]: reader, ids["fact"]: fact}), uuid4())


def test_only_late_local_missed_findings_grant_the_repair(monkeypatch):
    late_local = review(findings=["important"], late=[0], scale="local")
    assert check(monkeypatch, late_local, review())
    assert not check(monkeypatch, review(), review())  # nothing left to repair
    assert not check(monkeypatch, review(findings=["important"], scale="local"), review())  # new, not late
    assert not check(monkeypatch, review(findings=["important"], late=[0], scale="sequence"), review())
    assert not check(
        monkeypatch,
        review(findings=["important"], late=[0], scale="local", reason="revision_error"),
        review(),
    )
    assert not check(monkeypatch, late_local, review(findings=["blocking"], scale="local"))
    assert check(monkeypatch, review(findings=["important", "optional"], late=[0], scale="local"), review())
    assert not check(monkeypatch, late_local, review(), status="keep")
