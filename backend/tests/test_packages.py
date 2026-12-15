import copy
from pathlib import Path

import pytest

from podgen.domain.errors import ContractError
from podgen.domain.packages import ArtifactPackage, validate_package
from podgen.persistence.database import one, query
from podgen.persistence.packages import PackageImporter
from tests.support.packages import package


def test_typed_package_preserves_full_text_and_import_retry(repo, scope, producer, tmp_path):
    text = "ТЕСТ 🛰️е\u0301\r\n" + ("Полный абзац\n" * 20000) + "ПОСЛЕДНЯЯ СТРОКА"
    (tmp_path / "note.txt").write_bytes(text.encode())
    p = ArtifactPackage.model_validate(package())
    assert validate_package(p, tmp_path)["artifacts"] == 1
    importer = PackageImporter(repo)
    first = importer.import_package(*scope, p, tmp_path, producer=producer)
    second = importer.import_package(*scope, p, tmp_path, producer=producer)
    assert first[0].ref == second[0].ref
    assert repo.get(scope[0], first[0].ref).payload["answer_markdown"] == text


def test_serialization_retry_reuses_the_validated_file_contents(repo, scope, producer, tmp_path, monkeypatch):
    from podgen.persistence import packages

    path = tmp_path / "note.txt"
    path.write_text("Verified text")
    calls = []
    read_bytes, publish = Path.read_bytes, packages.publish

    def read(source):
        if source == path.resolve():
            calls.append("read")
        return read_bytes(source)

    def retry_after_insert(repo, tx, project, batch):
        calls.append("publish")
        result = publish(repo, tx, project, batch)
        if calls.count("publish") == 1:
            query(tx, "DO $$ BEGIN RAISE EXCEPTION 'retry' USING ERRCODE='40001'; END $$")
        return result

    monkeypatch.setattr(Path, "read_bytes", read)
    monkeypatch.setattr(packages, "publish", retry_after_insert)
    saved = PackageImporter(repo).import_package(
        *scope, ArtifactPackage.model_validate(package()), tmp_path, producer=producer
    )
    assert calls == ["read", "publish", "publish"]
    assert repo.get(scope[0], saved[0].ref).payload["answer_markdown"] == "Verified text"


def test_bad_package_rolls_back_all_artifacts(repo, scope, producer, tmp_path):
    (tmp_path / "note.txt").write_text("ТЕСТОВАЯ заметка")
    raw = package()
    broken = copy.deepcopy(raw["artifacts"][0])
    broken["key"] = "second"
    broken["payload"]["interpretations"] = [
        dict(
            text_selector=dict(field="answer_markdown", char_start=0, char_end=10000),
            basis_markers=[],
            kind="analogy",
            rationale="ТЕСТ",
            limitations=[],
        )
    ]
    raw["artifacts"].append(broken)
    p = ArtifactPackage.model_validate(raw)
    with pytest.raises(ValueError, match="note_selector_out_of_bounds"):
        PackageImporter(repo).import_package(*scope, p, tmp_path, producer=producer)
    with repo.database.transaction() as tx:
        assert (
            one(tx, "SELECT count(*) AS n FROM artifact_revisions WHERE project_id=:p", p=scope[0])["n"] == 0
        )


def test_package_cycles_unknown_refs_and_blob_corruption(tmp_path):
    (tmp_path / "note.txt").write_text("ТЕСТ")
    raw = package()
    raw["artifacts"][0]["input_keys"] = ["first"]
    with pytest.raises(ContractError, match="cyclic_package_references"):
        validate_package(ArtifactPackage.model_validate(raw), tmp_path)
    raw = package()
    raw["artifacts"][0]["payload"]["question_refs"] = [{"$artifact": "absent"}]
    with pytest.raises(ContractError, match="unknown_artifact_key"):
        validate_package(ArtifactPackage.model_validate(raw), tmp_path)
    raw = package()
    raw["blobs"] = [
        dict(key="blob", path="note.txt", media_type="text/plain", sha256="0" * 64, byte_length=4)
    ]
    with pytest.raises(ContractError, match="package_blob_integrity_error"):
        validate_package(ArtifactPackage.model_validate(raw), tmp_path)
    raw = package()
    raw["artifacts"][0]["payload"]["answer_markdown"] = {"$text": "../private.txt"}
    with pytest.raises(ContractError, match="package_path_outside_root"):
        validate_package(ArtifactPackage.model_validate(raw), tmp_path)
