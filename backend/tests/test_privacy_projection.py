"""PostgreSQL reference projection and exact payload retention."""

import json
from uuid import uuid4

import pytest
from sqlalchemy.exc import DataError, IntegrityError

from podgen.domain.references import walk_values
from podgen.persistence.database import json_text, one, query
from tests.privacy_projection_support import checksum, normalized_reference_payload, projection


def test_sql_projection_exact_shapes_full_unicode_and_old_insert_writer(repo, scope):
    project, _ = scope
    a, r = uuid4(), uuid4()
    artifact = dict(artifact_id=str(uuid4()), revision_id=str(a), kind="Policy")
    runtime = dict(record_id=str(r), record_kind="user_input")
    blob = dict(storage_key=f"{project}/blob", sha256=checksum(1), byte_length=7, media_type="text/plain")
    payload = dict(
        text="Full \0 original 🛰️",
        nested=[artifact, runtime, blob, artifact],
        diagnostic={**artifact, "extra": True},
        encoded=json.dumps(blob),
        nul_key={"\0": blob},
        escaped={"literal": r"\u0000", "slash_then_nul": "\\\0"},
    )
    record = uuid4()
    expected = sorted(
        [ref.model_dump(mode="json") for ref in {ref for _, _, ref in walk_values(payload)}], key=json_text
    )
    with repo.database.transaction() as tx:
        query(
            tx,
            "INSERT INTO runtime_records VALUES(:p,:r,'tool_execution',CAST(:body AS json),'project')",
            p=project,
            r=record,
            body=json_text(payload),
        )
        assert projection(tx, project, record) == expected
        assert one(
            tx,
            "SELECT payload::text AS raw FROM runtime_records WHERE project_id=:p AND record_id=:r",
            p=project,
            r=record,
        )["raw"] == json_text(payload)
        assert (
            one(
                tx,
                "SELECT payload FROM runtime_records WHERE project_id=:p AND record_id=:r",
                p=project,
                r=record,
            )["payload"]
            == payload
        )
        with pytest.raises(RuntimeError, match="rollback"):
            with tx.begin_nested():
                uncommitted = uuid4()
                query(
                    tx,
                    "INSERT INTO runtime_records VALUES(:p,:r,'tool_execution',CAST(:body AS json),'project')",
                    p=project,
                    r=uncommitted,
                    body=json_text(payload),
                )
                assert projection(tx, project, uncommitted)
                raise RuntimeError("rollback")
        assert not projection(tx, project, uncommitted)


def test_old_insert_normalizes_contract_accepted_reference_scalars_without_rewriting_payload(repo, scope):
    project, _ = scope
    payload, record = normalized_reference_payload(project), uuid4()
    expected = sorted({ref for _, _, ref in walk_values(payload)}, key=lambda ref: json_text(ref))
    raw = json_text(payload)
    with repo.database.transaction() as tx:
        query(
            tx,
            "INSERT INTO runtime_records VALUES(:p,:r,'tool_execution',CAST(:body AS json),'project')",
            p=project,
            r=record,
            body=raw,
        )
        assert projection(tx, project, record) == [ref.model_dump(mode="json") for ref in expected]
        assert (
            one(
                tx,
                "SELECT payload::text AS raw FROM runtime_records WHERE project_id=:p AND record_id=:r",
                p=project,
                r=record,
            )["raw"].encode()
            == raw.encode()
        )

    for value in (4.5, "4.5", "4e0"):
        invalid = {**payload["blobs"][0], "byte_length": value}
        with pytest.raises(ValueError):
            list(walk_values(invalid))
        with pytest.raises(DataError), repo.database.transaction() as tx:
            query(
                tx,
                "INSERT INTO runtime_records VALUES(:p,:r,'tool_execution',CAST(:body AS json),'project')",
                p=project,
                r=uuid4(),
                body=json_text({"blob": invalid}),
            )


def test_projection_preserves_literal_escapes_and_rejects_nul_inside_typed_ref(repo, scope):
    project, _ = scope
    for count in range(1, 7):
        # Literal backslashes followed by u0000 are valid metadata, not NUL.
        blob = dict(
            storage_key="prefix/" + "\\" * count + "u0000",
            sha256=checksum(count),
            byte_length=1,
            media_type="text/plain",
        )
        payload = {
            "text": "\\" * count + "\0",
            "ref": blob,
            "nested": {"key\0": {"same": blob}},
            "other": 'quoted " before literal \\u0000',
        }
        with repo.database.transaction() as tx:
            record = uuid4()
            query(
                tx,
                "INSERT INTO runtime_records VALUES(:p,:r,'tool_execution',CAST(:body AS json),'project')",
                p=project,
                r=record,
                body=json_text(payload),
            )
            assert projection(tx, project, record) == [blob]
            assert (
                one(
                    tx,
                    "SELECT payload::text AS raw FROM runtime_records WHERE project_id=:p AND record_id=:r",
                    p=project,
                    r=record,
                )["raw"].encode()
                == json_text(payload).encode()
            )
    with repo.database.transaction() as tx:
        with pytest.raises(IntegrityError):
            with tx.begin_nested():
                record = uuid4()
                query(
                    tx,
                    "INSERT INTO runtime_records VALUES(:p,:r,'tool_execution',CAST(:body AS json),'project')",
                    p=project,
                    r=record,
                    body=json_text({"blob": {**blob, "storage_key": "bad\0key"}}),
                )
        assert not projection(tx, project, record)


def test_reference_walk_preserves_shape_multiplicity_and_terminal_objects(database):
    # Raw provider JSON can contain duplicate keys, literal escapes and numbers
    # beyond PostgreSQL numeric. These are intentionally not jsonb documents.
    ref = '{"record_kind":"tool_execution","record_id":"x"}'
    nested = '{"kind":"Policy","artifact_id":"y","revision_id":' + ref + "}"
    other = '{"record_kind":"a","record_kind":"b","record_id":"z"}'
    raw = "[" + ",".join([ref, "[" + ref + "]", nested, other, "1e999999", '"text"']) + "]"

    def walk(tx, doc):
        return sorted(
            query(
                tx,
                "SELECT reference_kind,reference::text FROM podgen_runtime_references(CAST(:doc AS json))",
                doc=doc,
            )
        )

    with database.read_transaction() as tx:
        assert walk(tx, ref) == [("runtime", ref)]
        assert walk(tx, raw) == [("artifact", nested), ("runtime", ref), ("runtime", ref)]
        assert walk(tx, '"no references"') == []
