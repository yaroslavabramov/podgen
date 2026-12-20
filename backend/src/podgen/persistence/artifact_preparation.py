"""Operation-owned byte verification, never an authorization grant or process cache."""

import hashlib
from dataclasses import dataclass, field

from podgen.domain.contracts import validate_payload
from podgen.domain.contracts.common import BlobRef
from podgen.domain.errors import ContractError
from podgen.domain.references import walk_values

from .access_facts import access_facts
from .read_authorization import authorized_read, object_io


@dataclass(frozen=True)
class VerifiedBlob:
    owner: object
    project: object
    ref: BlobRef


def verified_bytes(repo, project, ref, body):
    if len(body) != ref.byte_length or hashlib.sha256(body).hexdigest() != ref.sha256:
        raise ContractError("blob_integrity_error")
    return VerifiedBlob(repo.objects, project, ref)


@dataclass
class PreparedPublication:
    owner: object
    project: object
    blobs: set = field(default_factory=set)

    def require(self, repo, project, ref):
        if self.owner is not repo.objects or self.project != project or ref not in self.blobs:
            raise ContractError("artifact_bytes_not_prepared")


def prepare_blobs(repo, project, references, *, verified=()):
    value = PreparedPublication(repo.objects, project)
    for proof in verified:
        if proof.owner is not repo.objects or proof.project != project:
            raise ContractError("artifact_bytes_scope_mismatch")
        value.blobs.add(proof.ref)
    missing = set(references) - value.blobs
    if missing:
        with repo.database.read_transaction() as tx, authorized_read(repo, tx):
            repo.authorize_project(tx, project, write=True)
            facts = access_facts(repo, tx)
            facts.blobs.load(project, [ref.storage_key for ref in missing])
            for ref in missing:
                facts.blobs.check(project, ref)
        with object_io(repo):
            for ref in missing:
                checksum, length = hashlib.sha256(), 0
                chunks = (
                    repo.objects.iter_read(project, ref)
                    if hasattr(repo.objects, "iter_read")
                    else (repo.objects.read(project, ref),)
                )
                for chunk in chunks:
                    checksum.update(chunk)
                    length += len(chunk)
                if length != ref.byte_length or checksum.hexdigest() != ref.sha256:
                    raise ContractError("blob_integrity_error")
                value.blobs.add(ref)
    return value


def prepare(repo, project, kind, payload, *, audience="project", verified=()):
    validate_payload(kind, payload)
    if audience not in ("project", "private"):
        raise ContractError("invalid_audience")
    required = {ref for _, _, ref in walk_values(payload) if isinstance(ref, BlobRef)}
    return prepare_blobs(repo, project, required, verified=verified)
