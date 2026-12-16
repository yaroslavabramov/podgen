"""Production project-audience journal over Repository and immutable runtime records."""

import io
from uuid import uuid5

from podgen.domain.acquisition import VERSION
from podgen.domain.contracts.common import CodeProducer
from podgen.domain.errors import Conflict
from podgen.persistence.acquisition_contracts import JournalBinding
from podgen.persistence.archive_authorization import archive_write
from podgen.persistence.session_locks import session_locks


class RestrictedSourceBytes(ValueError):
    def __init__(self):
        super().__init__("source_bytes_private")


class AcquisitionStore:
    def __init__(self, repo, project_id, operation_id):
        self.repo, self.project, self.operation = repo, project_id, operation_id
        self.completion = None
        self.outcomes, self.texts = {}, {}
        self.initial = {}

    def start(self, request):
        from .admission import start

        return start(self.repo, self.project, [(self, request)])[0]

    def stages(self, role, suffixes):
        keys = [role + ":" + suffix for suffix in suffixes]
        if all(key in self.initial for key in keys):
            return {key: self.initial.pop(key) for key in keys}
        return self.get_many(keys)

    def _binding(self, key):
        role, _, stage = key.rpartition(":")
        return JournalBinding(self.operation, stage, role)

    def ref(self, key):
        return self._binding(key).reference()

    def get(self, key):
        return self.get_many([key])[key]

    def get_many(self, keys):
        if len(keys) > 64:
            raise ValueError("acquisition_read_batch_too_large")
        if not keys:
            return {}
        from podgen.persistence.acquisition_reads import load

        refs = {key: self.ref(key) for key in dict.fromkeys(keys)}
        found = load(self.repo, self.project, tuple(refs.values()))
        return {key: found.get(ref.record_id) for key, ref in refs.items()}

    def put(self, key, payload):
        return archive_write(self.repo, self.project, lambda tx: self._put(tx, key, payload))

    def _put(self, tx, key, payload):
        from podgen.persistence.artifact_batch import publish
        from podgen.persistence.publication_plan import PublicationBatch

        try:
            return publish(
                self.repo, tx, self.project, PublicationBatch(runtimes=(self.node(key, payload),))
            )[key]
        except Conflict as error:
            if error.code == "runtime_id_reused_with_different_input":
                raise Conflict("source_acquisition_record_changed") from error
            raise

    def node(self, key, payload):
        from podgen.persistence.publication_plan import RuntimeNode

        binding = self._binding(key)
        return RuntimeNode(key, binding.reference(), payload, journal=binding)

    def receipt(self, key, body, media_type, build):
        from podgen.persistence.blob_publication import publish_staged
        from podgen.persistence.blob_registration import PrivateBlob

        def publish(tx, refs):
            return self._put(tx, key, build(refs[0]))

        # Staging is local. Registration checks both membership and public
        # provenance before object I/O and again under the publication lock.
        with self.repo.objects.stage(self.project, io.BytesIO(body), media_type) as staged:
            try:
                return publish_staged(self.repo, self.project, [staged], publish=publish, public_only=True)
            except PrivateBlob as error:
                raise RestrictedSourceBytes() from error

    def bytes(self, key, blob):
        return self.repo.read_runtime_blob(self.project, self.ref(key), blob)

    def producer(self, key):
        return CodeProducer(
            kind="code",
            component="source-acquisition",
            build_id=VERSION,
            operation_id=uuid5(self.operation, key),
        )

    def lock(self):
        return lock_sources(self.repo, self.project, [self.operation])


def lock_sources(repo, project, operations):
    return session_locks(
        repo.database,
        [f"source-acquisition:{project}:{operation}" for operation in operations],
        busy=Conflict("source_acquisition_busy"),
        authorize=lambda tx: repo.authorize_project(tx, project, write=True),
    )
