"""Shared packages test inputs and helpers."""

from uuid import uuid4


def package():
    return dict(
        format="podgen-fixture-v1",
        package_id=str(uuid4()),
        test_data=True,
        description="ТЕСТОВЫЙ engineering package, не экспертный материал",
        artifacts=[
            dict(
                key="first",
                kind="ResearchNote",
                payload=dict(
                    question_refs=[],
                    title="ТЕСТОВЫЙ полный ответ",
                    answer_markdown={"$text": "note.txt"},
                    citations=[],
                    interpretations=[],
                    limitations=["SYNTHETIC TEST"],
                    uncertainty_refs=[],
                    supersedes_note_refs=[],
                ),
                input_keys=[],
                audience="project",
                identity_of=None,
            )
        ],
        runtime_records=[],
        blobs=[],
        external_refs={},
    )
