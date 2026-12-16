"""The player reads only saved peaks and rechecks access after storage I/O."""

import io
import wave
from concurrent.futures import ThreadPoolExecutor

import pytest

from podgen.audio.media.waveform import metadata
from podgen.domain.errors import AccessDenied, ContractError
from podgen.runtime.evaluation.journal import EvaluationJournal
from podgen.web import media
from podgen.web.identity.memberships import MemberChange, change
from podgen.web.media_access import AudioSource
from tests.support.web_storage import separate_stores

from .support import sign_in, workspace


def test_metadata_never_downloads_the_wav_and_rechecks_access_after_head(database, monkeypatch):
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

        from contextlib import contextmanager
        from types import SimpleNamespace

        result = dict(waveform=metadata(raw))

        @contextmanager
        def recording(web, *_):
            source = AudioSource(web.repo, project, ref, blob, web.authorize)
            source.authorize()
            yield SimpleNamespace(
                source=source,
                subject=dict(result=result, source=dict(source=dict(utterances=[]))),
                configuration={},
            )

        monkeypatch.setattr(media, "episode_recording", recording)
        check = reader.check_available

        def revoke(*args):
            check(*args)
            change(owner, guest.initiator_id, MemberChange(expected_revision=1, role=None))

        with monkeypatch.context() as patch:
            patch.setattr(reader, "check_available", revoke)
            with pytest.raises(AccessDenied):
                media.describe(viewer, None, None)

        with ThreadPoolExecutor(max_workers=3) as pool:
            waveforms = list(pool.map(lambda web: media.describe(web, None, None), [owner] * 3))
        assert all(v["duration"] == 2 and v["peaks"] == [1] * 256 for v in waveforms)
        marker = writer.client.delete_object(**target)
        with pytest.raises(ContractError, match="blob_integrity_error"):
            media.describe(owner, None, None)
        writer.client.delete_object(**target, VersionId=marker["VersionId"])
        assert media.describe(owner, None, None) == waveforms[0]
        assert not reads
