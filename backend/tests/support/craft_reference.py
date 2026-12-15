"""Shared craft reference test inputs and helpers."""

from podgen.writing import craft_reference
from podgen.writing.behavior import BehaviorProfile


def reference_resource(tmp_path, monkeypatch):
    directory = tmp_path / "current"
    directory.mkdir()
    resource = directory / "style-reference-ru.md"
    raw = "Source material\r\nДословный русский образец.\r\n".encode()
    resource.write_bytes(raw)
    monkeypatch.setattr(craft_reference, "files", lambda _: tmp_path)
    # Give this release a temporary reference to exercise missing, changed and archived bytes.
    monkeypatch.setattr(
        BehaviorProfile, "craft", lambda _, language: craft_reference.load_reference(language)
    )
    return resource, raw
