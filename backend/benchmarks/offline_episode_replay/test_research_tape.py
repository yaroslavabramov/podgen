import json
import shutil

import pytest
from research_tape import ResearchTape, compare_research


def test_research_receipts_are_bound_to_dispatch(tmp_path):
    root = tmp_path / "original"
    root.mkdir()
    request = dict(method="POST", body=dict(question="test"))
    (root / "request.json").write_text(json.dumps(request))
    for i, (action, job) in enumerate([("submit", None), ("get", "one")], 1):
        folder = root / f"exchange-{i}"
        folder.mkdir()
        (folder / "intent.json").write_text(json.dumps(dict(operation=action, provider_job_id=job)))
        (folder / "receipt.json").write_text(
            json.dumps(dict(status_code=200, headers={}, complete=True, error=None))
        )
        (folder / "response.bin").write_bytes(bytes([i]))
    fresh = ResearchTape(root, admitted=False)
    with pytest.raises(AssertionError, match="request changed"):
        fresh.submit({}, "")
    assert fresh.submit(request, "").body == b"\x01"
    with pytest.raises(AssertionError, match="count changed"):
        fresh.verify()
    with pytest.raises(AssertionError, match="request changed"):
        fresh.submit(request, "")
    with pytest.raises(AssertionError, match="request changed"):
        fresh.get(request, "other", "")
    assert fresh.get(request, "one", "").body == b"\x02"
    fresh.verify()
    resumed = ResearchTape(root, admitted=True)
    with pytest.raises(AssertionError, match="Unexpected research"):
        resumed.submit(request, "")
    resumed.verify()
    replay = tmp_path / "replay"
    shutil.copytree(root, replay)
    assert compare_research(root, replay) == 2
    (replay / "exchange-1" / "response.bin").write_bytes(b"changed")
    with pytest.raises(AssertionError, match="receipt changed"):
        compare_research(root, replay)
