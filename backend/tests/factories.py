"""SYNTHETIC engineering data. No expert verification or production qualification."""

import io
from uuid import uuid4

from podgen.domain.contracts.common import RuntimeRef
from podgen.persistence.repository import timestamp

QUESTION = "Как GPS-приёмник определяет положение, если его часы неточны?"
ANSWER = (
    "Приёмник совместно оценивает три координаты и общее смещение своих часов. "
    "Поэтому измеренный путь называют псевдодальностью: в него входит ошибка часов приёмника. "
    "В обычной трёхмерной постановке четыре независимых измерения дают четыре уравнения. "
    "Это не означает, что любые четыре спутника всегда обеспечат точное решение: важны геометрия "
    "и ошибки измерений. Здесь описан учебный упрощённый случай, а не все режимы GNSS."
)


class Factory:
    def __init__(self, repo, project, episode, producer):
        self.repo, self.project, self.episode, self.producer = repo, project, episode, producer

    def make(self, kind, payload, **kwargs):
        return self.repo.create(
            self.project,
            kind,
            payload,
            producer=self.producer,
            operation_id=uuid4(),
            episode_id=self.episode,
            **kwargs,
        )

    def setup(self):
        self.policies = {
            kind: self.make("Policy", dict(policy_kind=kind, rules={"test_data": True})).ref.model_dump(
                mode="json"
            )
            for kind in ("source", "quality", "audio", "data", "operations", "evaluation")
        }
        self.model = self.make(
            "ModelProfile",
            dict(
                provider="test-only",
                api_family="synthetic",
                model_id="no-real-model",
                model_revision_or_alias="test-v1",
                adapter_version="test-v1",
                allowed_roles=["writer"],
                supported_modalities=["text"],
                context_limit=100000,
                output_limit=10000,
                structured_output_mode="json",
                tool_call_mode="none",
                parallel_tool_policy="none",
                generation_parameters={},
                timeout_policy={},
                data_retention_policy_ref=self.policies["data"],
                caching_policy={},
                fallback_profile_refs=[],
                configured_languages=["ru"],
            ),
        )
        return self

    def source(self, text=ANSWER):
        blob = self.repo.save_blob(self.project, io.BytesIO(text.encode()), "text/plain; charset=utf-8")
        runtime = RuntimeRef(record_kind="acquisition_record", record_id=uuid4())
        self.repo.append_runtime(self.project, runtime, {"test_data": True})
        source = self.make(
            "SourceRevision",
            dict(
                source_id=str(uuid4()),
                original_blob=blob.model_dump(mode="json"),
                requested_uri="test://gps-fixture",
                resolved_uri="test://gps-fixture",
                redirect_chain=[],
                acquired_at=timestamp(),
                response_metadata=dict(status=200, content_type="text/plain"),
                creators=[],
                acquisition_kind="upload",
                acquisition_record_ref=runtime.model_dump(mode="json"),
                rights=dict(
                    access_class="project",
                    storage_policy_ref=self.policies["data"],
                    publication_policy_ref=self.policies["data"],
                ),
                source_metadata_evidence=[],
                limitations=["ТЕСТОВЫЕ инженерные данные, не первоисточник"],
            ),
        )
        return source, blob
