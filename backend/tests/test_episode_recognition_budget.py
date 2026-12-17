from uuid import uuid4

import pytest

from podgen.audio.http import HttpReceipt
from podgen.domain.canonical import digest
from podgen.domain.errors import Conflict
from podgen.runtime.evaluation.audio.fidelity import service
from podgen.runtime.evaluation.audio.fidelity.budget import BUDGET_KEY, budget
from podgen.runtime.evaluation.audio.fidelity.contracts import FidelityConfigV3, prefix
from podgen.runtime.evaluation.audio.journal import AudioJournal


def test_episode_delivery_budget_covers_master_parts_retries_and_concurrent_resume(repo, scope, monkeypatch):
    journal = AudioJournal(repo, scope[0], uuid4())
    journal.put(BUDGET_KEY, budget("0.50"))
    monkeypatch.setenv("FISH_API_KEY", "fixture")
    monkeypatch.setattr(service, "process", lambda *_: ("candidates_generated", {}))

    def prepared_audit(subject, minutes):
        kind = "assembly" if subject == "master" else "comparison_result"
        ref = journal.put(subject, dict(kind=kind))
        audit = FidelityConfigV3(
            audit_id=uuid4(),
            comparison_run_id=journal.run_id,
            subject=dict(kind=kind, ref=ref),
            delivery_budget_ref=journal.ref(BUDGET_KEY),
            price=dict(usd_per_audio_minute="0.006", source_url="fixture", checked_at="2026-12-03"),
            max_cost_usd="0.50",
            reservation_usd="0.50",
        )
        wire = journal.blob(subject.encode(), "multipart/form-data")
        journal.put(
            prefix(audit.audit_id) + ":manifest",
            dict(
                configuration_hash=digest(audit.model_dump(mode="json")),
                transport_proof=dict(sample_frames=minutes * 60 * 24000, sample_rate_hz=24000),
                request=subject,
                wire_blob=wire,
            ),
        )
        return audit

    master = prepared_audit("master", 45)
    retake = prepared_audit("retake", 18)
    final = prepared_audit("final", 3)
    calls = []

    class Recognizer:
        def submit(self, request, body, credential):
            calls.append(request)
            if request == "master":
                with pytest.raises(Conflict, match="evaluation_run_busy"):
                    service.run(journal, retake, self)
            status = 402 if calls == ["master", "retake"] else 200
            return HttpReceipt(status, {}, b"fixture", 20)

    recognizer = Recognizer()
    assert service.run(journal, master, recognizer) == "candidates_generated"
    assert service.run(journal, master, recognizer) == "candidates_generated"
    assert service.run(journal, retake, recognizer) == "provider_rejected"
    retry = dict(reason="Provider credit restored", max_total_requests=2, max_total_cost_usd="0.50")
    assert service.run(journal, retake, recognizer, retry_policy=retry) == "candidates_generated"
    assert service.run(journal, final, recognizer) == "budget_exhausted"
    assert service.run(journal, final, recognizer) == "budget_exhausted"
    assert calls == ["master", "retake", "retake"]
    keys = [prefix(audit.audit_id) for audit in (master, retake, final)]
    intents = journal.get_many(
        [keys[0] + ":submit", keys[1] + ":submit", keys[1] + ":retry:1:submit", keys[2] + ":submit"]
    )
    assert [row and row["reservation_usd"] for row in intents] == [
        "0.270000000",
        "0.108000000",
        "0.108000000",
        None,
    ]
