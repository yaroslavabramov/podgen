import json
from copy import deepcopy

import pytest

from podgen.audio.http import HttpReceipt
from podgen.domain.errors import ContractError
from podgen.runtime.recording.fidelity import processing
from podgen.runtime.recording.fidelity.deliveries import deliveries
from podgen.runtime.recording.fidelity.export import export
from podgen.runtime.recording.fidelity.service import reprocess, run
from tests.support.audio_fidelity_candidates import recognition, report
from tests.support.audio_fidelity_evaluation import ASR, setup


def test_explicit_retry_preserves_the_original_request_and_wire(monkeypatch):
    j, c = setup(monkeypatch)
    refused = ASR(HttpReceipt(503, {}, b"service unavailable", 5))
    assert run(j, c, refused) == "provider_rejected"
    frozen = deepcopy(j.records)
    recovered = ASR()
    assert run(j, c, recovered) == "provider_rejected" and not recovered.calls
    assert (
        run(
            j,
            c,
            recovered,
            retry_policy=dict(reason="Provider recovered", max_total_cost_usd="0.04"),
        )
        == "candidates_generated"
    )
    assert all(j.records[k] == v for k, v in frozen.items())
    assert recovered.calls[0][1] == refused.calls[0][1]
    assert len(deliveries(j, c)) == 2
    assert run(j, c, recovered) == "candidates_generated" and len(recovered.calls) == 1


def test_only_reservations_limit_separately_approved_recognition_retries(monkeypatch):
    journal, config = setup(monkeypatch)
    transport = ASR(HttpReceipt(429, {}, b"refused", 5))
    approval = dict(reason="Explicit retry", max_total_cost_usd="0.08")
    assert run(journal, config, transport) == "provider_rejected"
    for _ in range(3):
        assert run(journal, config, transport, retry_policy=approval) == "provider_rejected"
    assert run(journal, config, transport, retry_policy=approval) == "budget_exhausted"
    assert len(transport.calls) == len(deliveries(journal, config)) == 4


def test_retry_rejects_unknown_and_enforces_total_reservations(monkeypatch):
    j, c = setup(monkeypatch)
    unknown = ASR(HttpReceipt(200, {}, b"partial", 5, False, "ReadTimeout"))
    run(j, c, unknown)
    with pytest.raises(ContractError):
        run(j, c, ASR(), retry_policy=dict(reason="retry", max_total_cost_usd="1"))
    assert len(deliveries(j, c)) == 1
    j, c = setup(monkeypatch)
    rejected = ASR(HttpReceipt(503, {}, b"rejected", 5))
    run(j, c, rejected)
    assert (
        run(j, c, rejected, retry_policy=dict(reason="retry", max_total_cost_usd="0.02"))
        == "budget_exhausted"
    )
    assert len(rejected.calls) == 1


def test_failed_reprocess_exposes_current_failure_and_immutable_last_success(monkeypatch, tmp_path):
    j, c = setup(monkeypatch)
    run(j, c, ASR())
    first = export(j, c, tmp_path)
    success = first["current"]["current_result"]
    archived = tmp_path / success["path"]
    original = archived.read_bytes()
    mtime = archived.stat().st_mtime_ns
    monkeypatch.setattr(
        processing, "generate", lambda *a, **k: (_ for _ in ()).throw(ContractError("injected_failure"))
    )
    assert reprocess(j, c, "Explicit local recalculation") == "response_invalid"
    current = export(j, c, tmp_path)
    assert current["candidates"] == 0 and current["current"]["current_result"] is None
    assert current["current"]["last_successful_result"] == success
    assert json.loads((tmp_path / "candidates.json").read_text())["report"] is None
    assert archived.read_bytes() == original and archived.stat().st_mtime_ns == mtime


@pytest.mark.parametrize(
    "words,digits",
    [
        ("пятьсот тридцать пять", "535"),
        ("одна тысяча двести сорок два", "1242"),
        ("два миллиона триста тысяч пятьсот", "2300500"),
        ("два человека", "2 человека"),
        ("девятнадцатого", "19"),
        ("тридцать", "30"),
        ("восемнадцать", "18"),
        ("семьсот", "700"),
        ("сорок", "40"),
        ("один сказал", "1 сказал"),
        ("первого человека", "1 человека"),
        ("тысяча восемьсот шестьдесят шестого года", "1866 года"),
        ("тысяча восемьсот пятьдесят четвертом", "1850 четвертом"),
    ],
)
def test_unambiguous_integer_surfaces_preserve_raw_spans(words, digits):
    result = report(words, recognition(digits))
    assert not [c for c in result["candidates"] if c["kind"] == "script_discrepancy"]
    assert result["normalization_equivalences"]
    item = result["normalization_equivalences"][0]
    assert item["expected_tokens"][0]["text"] in words
    assert all(t["char_end"] > t["char_start"] for t in item["expected_tokens"])


@pytest.mark.parametrize(
    "words,digits",
    [
        ("сто, двадцать", "120"),
        ("один два", "12"),
        ("три целых пять десятых", "35"),
        ("−12", "12"),
        ("двадцать три недели", "23 дня"),
        ("не двадцать три", "23"),
        ("пятьсот тридцать пять", "536"),
    ],
)
def test_ambiguous_and_changed_values_units_negation_remain_candidates(words, digits):
    assert report(words, recognition(digits))["candidates"]


@pytest.mark.parametrize(
    "words,digits",
    [
        ("двадцать ноль", "20"),
        ("сто\nдвадцать", "120"),
        ("два тысяч", "2000"),
    ],
)
def test_incomplete_or_malformed_number_grammar_is_not_collapsed(words, digits):
    assert report(words, recognition(digits))["candidates"]


@pytest.mark.parametrize(
    "words,digits",
    [
        ("двухсот тридцати", "230"),
        ("восьмисот девяноста шести", "896"),
        ("тридцать первого августа", "31 августа"),
        ("третьего сентября", "3 сентября"),
    ],
)
def test_explicit_genitive_counts_and_calendar_days(words, digits):
    assert not [
        c for c in report(words, recognition(digits))["candidates"] if c["kind"] == "script_discrepancy"
    ]


@pytest.mark.parametrize(
    "words,digits",
    [
        ("миллион тысяча", "1001000"),
        ("сто ноль", "100"),
        ("пятьсот тридцати пяти", "535"),
        ("двадцати первого августа", "21 августа"),
    ],
)
def test_ambiguous_scale_or_ordinal_context_stays_literal(words, digits):
    assert report(words, recognition(digits))["candidates"]


@pytest.mark.parametrize("words,digits", [("один тысяча", "1000"), ("две миллиона", "2000000")])
def test_malformed_scale_gender_remains_for_audio_review(words, digits):
    assert report(words, recognition(digits))["candidates"]


@pytest.mark.parametrize("words,digits", [("тысяча ноль", "1000"), ("миллион ноль", "1000000")])
def test_trailing_zero_after_scale_remains_uncertain(words, digits):
    assert report(words, recognition(digits))["candidates"]


def test_reprocessing_reuses_matching_schemas_and_publishes_only_changes(monkeypatch):
    journal, config = setup(monkeypatch)
    assert run(journal, config, ASR()) == "candidates_generated"
    original = processing.revisions(journal, config.audit_id)[0]["prepared"]
    store, batches = journal.blob_many, []

    def capture(values):
        batches.append(values)
        return store(values)

    monkeypatch.setattr(journal, "blob_many", capture)
    assert reprocess(journal, config, "Same schemas") == "candidates_generated"
    assert not batches
    schema = processing.schema_bytes
    changed = (b'{"title":"revised recognition"}', "application/schema+json")
    monkeypatch.setattr(
        processing,
        "schema_bytes",
        lambda model: changed if model is processing.Recognition else schema(model),
    )
    assert reprocess(journal, config, "Updated recognition schema") == "candidates_generated"
    assert batches == [[changed]]
    current = processing.revisions(journal, config.audit_id)[-1]["prepared"]
    assert current["recognition_schema_blob"] != original["recognition_schema_blob"]
    assert current["candidates_schema_blob"] == original["candidates_schema_blob"]


def test_receipt_survives_interrupted_processing_without_rereading_fresh_media(monkeypatch):
    from podgen.runtime.recording.fidelity.service import run_with_report

    journal, config = setup(monkeypatch)
    provider = ASR()
    reads = []
    original, publish = journal.bytes, journal.put_many

    def read(key, blob):
        if key.endswith(":receipt") or blob == journal.get(key)["wire_blob"]:
            reads.append(key)
        return original(key, blob)

    def interrupt(entries):
        if any(key.endswith(":result") for key in entries):
            raise RuntimeError("lost_worker")
        publish(entries)

    monkeypatch.setattr(journal, "bytes", read)
    with monkeypatch.context() as patch:
        patch.setattr(journal, "put_many", interrupt)
        with pytest.raises(RuntimeError, match="lost_worker"):
            run(journal, config, provider)
    assert not reads
    assert processing.revisions(journal, config.audit_id) == []
    status, recovered = run_with_report(journal, config, provider)
    assert status == "candidates_generated" and recovered
    assert len(reads) == 1 and reads[0].endswith(":receipt")
    assert len(provider.calls) == 1
    assert run_with_report(journal, config, provider) == (status, recovered)
    assert len(reads) == len(provider.calls) == 1
