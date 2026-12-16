from pathlib import Path
from types import SimpleNamespace

import pytest

from podgen.audio.media import ffmpeg
from podgen.domain.errors import ContractError


def test_versions_follow_tool_replacement_and_recheck_availability(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    calls = []

    def banner(args):
        path, option = args
        assert option == "-version"
        calls.append(Path(path).name)
        return SimpleNamespace(stdout=Path(path).read_bytes())

    monkeypatch.setattr(ffmpeg, "run", banner)
    for name in ("ffmpeg", "ffprobe"):
        tool = tmp_path / name
        tool.write_text("first\n")
        tool.chmod(0o755)
    versions = ffmpeg.tools()
    versions["ffmpeg"] = "changed"
    assert ffmpeg.tools() == {"ffmpeg": "first", "ffprobe": "first"}
    assert calls == ["ffmpeg", "ffprobe"]

    other = tmp_path / "new"
    other.write_text("later\n")
    other.chmod(0o755)
    other.replace(tmp_path / "ffmpeg")
    assert ffmpeg.tools()["ffmpeg"] == "later"
    assert calls == ["ffmpeg", "ffprobe", "ffmpeg"]
    (tmp_path / "ffprobe").unlink()
    with pytest.raises(ContractError, match="audio_ffmpeg_and_ffprobe_required"):
        ffmpeg.tools()
