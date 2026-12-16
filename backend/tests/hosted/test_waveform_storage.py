"""Only a fully verified, still authorized cold read may publish a reusable waveform."""

import io
import wave
from concurrent.futures import ThreadPoolExecutor

import pytest

from podgen.domain.errors import AccessDenied, ContractError
from podgen.persistence.database import one
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.web import media, waveform_cache
from podgen.web.identity.memberships import MemberChange, change
from podgen.web.media_access import AudioSource
from tests.support.web_storage import separate_stores

from .support import sign_in, workspace


def test_verified_stream_ignores_no_trailing_data_and_reopens_after_a_restore(database, monkeypatch):
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        wav.writeframes(b"\x10\x00" * 32000)
    raw = output.getvalue() + b"!" * (1024 * 1024)
    with separate_stores(monkeypatch) as (writer, reader):
        secret = sign_in(database)
        worker = workspace(database, writer, secret)
        project = worker.project
        blob = worker.repo.save_blob(project, io.BytesIO(raw), "audio/wav")
        ref = EvaluationJournal(worker.repo, project).record(dict(audio=blob.model_dump(mode="json")))
        target = dict(Bucket=writer.bucket, Key=blob.storage_key)
        owner = workspace(database, reader, secret)
        guest_secret = sign_in(database)
        guest = workspace(database, reader, guest_secret)
        change(owner, guest.initiator_id, MemberChange(expected_revision=0, role="viewer"))
        viewer = workspace(database, reader, guest_secret, project)
        get, reads = reader.client.get_object, []

        def capture(**kwargs):
            reads.append(kwargs)
            return get(**kwargs)

        monkeypatch.setattr(reader.client, "get_object", capture)

        def load(web):
            source = AudioSource(web.repo, project, ref, blob, web.authorize)
            source.authorize()
            return waveform_cache.load(source, media.ALGORITHM, media.waveform, authorize=source.authorize)

        # A decoder that stops at the data chunk cannot catch this corruption.
        corrupt = writer.client.put_object(**target, Body=raw[:-1] + b"?", ContentType="audio/wav")
        with pytest.raises(ContractError, match="blob_integrity_error"):
            load(owner)
        writer.client.delete_object(**target, VersionId=corrupt["VersionId"])

        def revoke(**kwargs):
            response = get(**kwargs)
            change(owner, guest.initiator_id, MemberChange(expected_revision=1, role=None))
            return response

        monkeypatch.setattr(reader.client, "get_object", revoke)
        with pytest.raises(AccessDenied):
            load(viewer)
        with database.read_transaction() as tx:
            assert not one(tx, "SELECT 1 FROM web_audio_waveforms WHERE project_id=:p", p=project)
        monkeypatch.setattr(reader.client, "get_object", capture)
        reads.clear()
        with ThreadPoolExecutor(max_workers=3) as pool:
            waveforms = list(pool.map(load, [owner] * 3))
        assert all(v["duration"] == 2 and v["peaks"] == [1] * 256 for v in waveforms)
        assert len(reads) == 1 and "Range" not in reads[0]
        marker = writer.client.delete_object(**target)
        with pytest.raises(ContractError, match="blob_integrity_error"):
            load(owner)
        writer.client.delete_object(**target, VersionId=marker["VersionId"])
        assert load(owner) == waveforms[0] and len(reads) == 1
