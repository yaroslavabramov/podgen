"""Read a gapless material history and bind each page to an authorized source."""

from podgen.domain.contracts.common import ArtifactRef, BlobRef, RuntimeRef
from podgen.domain.errors import ContractError
from podgen.persistence.text_source import verified_text
from podgen.sources.material_requests import SourceAdmission

BATCH = 64


def own_entries(journal, *, start=0):
    """Admissions are numbered without gaps; read them in authorized batches, not one by one."""
    index = start
    while True:
        keys = [f"material-admission:{i}" for i in range(index, index + BATCH)]
        rows = journal.get_many(keys)
        for key in keys:
            row = rows.get(key)
            if row is None:
                return
            yield dict(row, _admission_ref=journal.ref(key).model_dump(mode="json"))
        index += BATCH


def entries(journal, *, inherited=None, previous=()):
    if inherited is None:
        inherited = journal.get("material-inheritance") or {}
    refs = inherited.get("admission_refs", [])
    if previous:
        # Inheritance is frozen before the first local append. Only a complete
        # previously admitted prefix can act as the cursor for further reads.
        count = len(previous) - len(refs)
        expected = [RuntimeRef.model_validate(ref) for ref in refs]
        expected.extend(journal.ref(f"material-admission:{i}") for i in range(count))
        if list(previous) != expected:
            raise ContractError("research_admission_prefix_mismatch")
        yield from own_entries(journal, start=count)
        return
    for offset in range(0, len(refs), BATCH):
        batch = refs[offset : offset + BATCH]
        rows = journal.repo.get_runtime_many(
            journal.project, [RuntimeRef.model_validate(ref) for ref in batch]
        )
        for row, ref in zip(rows, batch, strict=True):
            yield dict(row, _admission_ref=ref)
    yield from own_entries(journal)


def load_admission(journal, row):
    with journal.read_operation():
        reference = (
            RuntimeRef.model_validate(row["_admission_ref"])
            if "_admission_ref" in row
            else journal.ref(row["record_key"])
        )
        journal.repo.authorize_runtime(journal.project, reference)
        admission = load_batch(journal, [row])[0]
        admission.text.verify()
        # Remote verification ends the earlier metadata snapshot.
        journal.repo.authorize_runtime(journal.project, reference)
        return admission


def load_batch(journal, rows):
    """Load the immutable bindings together. Text ranges verify bytes on first use."""
    refs = [
        RuntimeRef.model_validate(row["source"]["report_ref"])
        if row["source"].get("kind") == "research_report"
        else ArtifactRef.model_validate(row["source"]["representation_ref"])
        for row in rows
    ]
    reports = [ref for ref in refs if isinstance(ref, RuntimeRef)]
    artifacts = [ref for ref in refs if isinstance(ref, ArtifactRef)]
    payloads = {}
    if reports:
        payloads.update(zip(reports, journal.repo.get_runtime_many(journal.project, reports), strict=True))
    if artifacts:
        documents = journal.repo.get_many(journal.project, artifacts)
        payloads.update((ref, doc.payload) for ref, doc in zip(artifacts, documents, strict=True))
    return [_admission(journal, row, ref, payloads[ref]) for row, ref in zip(rows, refs, strict=True)]


def _admission(journal, row, ref, payload):
    source = dict(
        row["source"],
        admission_ref=row.get("_admission_ref") or journal.ref(row["record_key"]).model_dump(mode="json"),
    )
    if isinstance(ref, RuntimeRef):
        blob = BlobRef.model_validate(payload["report_text_blob"])
        if blob.sha256 != row["sha256"]:
            raise ContractError("research_added_report_hash_mismatch")
    else:
        if payload["source_revision_ref"] != source["source_revision_ref"]:
            raise ContractError("research_added_source_revision_mismatch")
        blob = BlobRef.model_validate(payload["canonical_text_blob"] or payload["content_blob"])
        if blob.sha256 != row["sha256"]:
            raise ContractError("research_added_source_hash_mismatch")
    text = verified_text(journal.repo, journal.project, ref, blob)
    text.authorize()
    return SourceAdmission(source["source_id"], source["title"], text, blob.sha256, ref, source)
