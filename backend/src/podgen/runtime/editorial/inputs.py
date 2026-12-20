"""Research inputs of a run, authorized against their exact source bytes."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from hashlib import sha256
from itertools import batched
from typing import Callable

from pydantic import TypeAdapter

from podgen.domain.author_document import AuthorDocument
from podgen.domain.contracts.common import ArtifactRef, BlobRef, RuntimeRef
from podgen.domain.errors import ContractError
from podgen.persistence.read_authorization import read_operation
from podgen.persistence.repository import Repository
from podgen.persistence.text_source import verified_text
from podgen.research.materials.catalog import AdmissionPrefix
from podgen.research.materials.contracts import ResearchPacket
from podgen.research.materials.directory import open_directory
from podgen.research.materials.sections import partition, source_mapping
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.plans import load_approved_plan
from podgen.runtime.requests.source_tool_contract import KEY as TOOL_KEY

SOURCE_REF = TypeAdapter(ArtifactRef | RuntimeRef)


def _parents(command):
    return tuple(
        parent
        for parent in (
            command.planning_parent_run_id,
            command.editorial_parent_run_id,
            command.material_parent_run_id,
        )
        if parent is not None
    )


@dataclass(frozen=True)
class RunMaterials:
    repo: Repository
    generation: Repository
    material_acquirer: Callable | None = None

    def resolver(self, command, materials, *, manifest=None):
        from podgen.research.materials.resolver import ResearchMaterialResolver

        options = dict(acquire=self.material_acquirer) if self.material_acquirer is not None else {}
        journal = WritingJournal(self.repo, command.project_id)
        if manifest is not None:
            from podgen.research.materials.report_contract import KEY

            contract = manifest.get(TOOL_KEY)
            options["report_delivery"] = contract.get(KEY) if contract else None
            from podgen.research.line.pinning import from_manifest as research_backend

            options["research_backend"] = research_backend(manifest)
        return ResearchMaterialResolver(journal, materials, parent_run_ids=_parents(command), **options)

    def load(self, command):

        if (
            command.plan_mode == "fixed-plan"
            and command.fixed_plan_input_ref is None
            and command.initial_script_ref is None
            and command.editorial_parent_run_id is None
        ):
            raise ContractError("fixed_editorial_input_required")
        materials = load_materials(
            self.generation,
            command.project_id,
            command.author_ref,
            case_id=command.case_id,
            fixed_ref=command.fixed_plan_input_ref,
        )
        from podgen.research.materials.catalog import restore

        journal = WritingJournal(self.repo, command.project_id)
        restored = restore(journal, command.run_id, materials, parent_run_ids=_parents(command))
        return replace(
            materials,
            runtime_admissions=list(restored),
            admission_prefix=AdmissionPrefix(command.run_id, materials.shared_ref, restored),
        )


def generation_repo(repo):
    return type(repo)(repo.database, repo.objects, repo.actor_id)


@dataclass(frozen=True)
class ResearchMaterials:
    packet: ResearchPacket
    shared_ref: RuntimeRef
    documents: tuple
    fixed: object | None = None
    fixed_ref: RuntimeRef | None = None
    authorize: Callable[[], object] | None = field(default=None, compare=False, repr=False)

    # Run-local admissions never participate in the frozen packet/material hash.
    runtime_admissions: list = field(default_factory=list, compare=False, repr=False)
    runtime_annex: dict = field(default_factory=dict, compare=False, repr=False)
    document_bindings: dict | None = field(default=None, compare=False, repr=False)

    # The immutable input already carries the acquisition contract. Keep it
    # out of model-facing payloads and do not reopen the report to recover it.
    preparation: dict | None = field(default=None, compare=False, repr=False)
    admission_prefix: AdmissionPrefix | None = field(default=None, compare=False, repr=False)

    def for_execution(self, store, run_id):
        """An execution-owned view; its callable checks current rights on every use.

        Frozen packet identity and run-local admission containers are shared.
        This value carries an input owner, never an authorization snapshot.
        """
        if run_id not in store.last_input:
            raise ContractError("execution_material_inputs_not_prepared")
        return replace(self, authorize=lambda: store.authorize_inputs(run_id))

    @property
    def case_id(self):
        return self.packet.assignment.key

    @property
    def format(self):
        return self.packet.assignment.format

    @property
    def output_language(self):
        return self.packet.assignment.output_language

    @property
    def speaker_labels(self):
        return tuple(row.label for row in self.packet.assignment.speakers)

    @property
    def material_catalog(self):
        return [section.material_id for section in self.packet.sections]

    def as_payload(self):
        payload = dict(
            contract="editorial-role-packets/1",
            shared_input_ref=self.shared_ref.model_dump(mode="json"),
            editorial_input=self.packet.model_dump(mode="json"),
            fixed_input_ref=self.fixed_ref.model_dump(mode="json") if self.fixed_ref else None,
            fixed_input=self.fixed.model_dump(mode="json") if self.fixed else None,
            documents=[],
        )
        for spec, document in zip(self.packet.documents, self.documents, strict=True):
            item = dict(path=document.path, sha256=document.sha256, ref=document.ref.model_dump(mode="json"))
            if self.document_bindings is None:
                item["text"] = document.text
            else:
                item["blob"] = self.document_bindings[spec.key]["blob"]
            payload["documents"].append(item)
        if self.document_bindings is not None:
            payload["source_access"] = "content-addressed-research-text/2"
        return payload


def load_materials(repo, project, ref, *, case_id, fixed_ref=None):

    with read_operation(repo):
        materials = _load_materials(repo, project, ref, case_id=case_id, fixed_ref=fixed_ref)
        # A remote report/plan read may have closed the first metadata snapshot.
        # Reauthorize the complete frozen input before publishing this view.
        repo.authorize_runtime(project, ref)
        if fixed_ref is not None:
            # A journal clearance is evaluator-owned. The primary corpus still
            # passes ordinary generation authorization; reuse never publishes it.

            repo.authorize_runtime(project, fixed_ref)
        return materials


def _load_materials(repo, project, ref, *, case_id, fixed_ref=None):
    directory = open_directory(repo, project, ref, case_id)
    packet = directory.packet
    lazy = (directory.preparation or {}).get("contract") == "research-material-preparation/2"
    documents = []
    origins = {
        spec.key: SOURCE_REF.validate_python(directory.bindings[spec.key]["ref"]) for spec in packet.documents
    }
    representations = {}
    refs = dict.fromkeys(origin for origin in origins.values() if isinstance(origin, ArtifactRef))
    for batch in batched(refs, 64):
        rows = repo.get_many(project, batch)
        representations.update((origin, row.payload) for origin, row in zip(batch, rows, strict=True))
    for spec in packet.documents:
        row = directory.bindings[spec.key]
        origin = origins[spec.key]
        blob = BlobRef.model_validate(row["blob"])
        if isinstance(origin, ArtifactRef):
            value = representations[origin]
            if origin.kind != "SourceRepresentation" or blob.model_dump(mode="json") != (
                value.get("canonical_text_blob") or value["content_blob"]
            ):
                raise ContractError("research_source_blob_binding_mismatch")
            raw = None if lazy else repo.read_blob(project, origin, blob)
        else:
            value = repo.get_runtime(project, origin)
            if origin != packet.report_result_ref or value.get("report_text_blob") != blob.model_dump(
                mode="json"
            ):
                raise ContractError("research_report_blob_binding_mismatch")
            raw = None if lazy else repo.read_runtime_blob(project, origin, blob)
        if (raw is not None and sha256(raw).hexdigest() != spec.sha256) or blob.sha256 != spec.sha256:
            raise ContractError("research_material_hash_mismatch")

        text = verified_text(repo, project, origin, blob) if lazy else raw.decode("utf-8")
        if spec.key == "report" and lazy:
            text = str(text)
        documents.append(AuthorDocument(spec.source_path, text, spec.sha256, origin))
    loaded = {spec.key: doc.text for spec, doc in zip(packet.documents, documents, strict=True)}
    for section in packet.sections:
        if section.document not in loaded or not 0 <= section.start < section.end <= len(
            loaded[section.document]
        ):
            raise ContractError("research_section_range_mismatch")
    report = loaded["report"]
    mapping = source_mapping(report)
    numbered = {s.report_number: s for s in packet.sources if s.report_number is not None}
    if set(mapping) != set(numbered) or any(
        numbered[n].source_id != f"S{n}" or numbered[n].reported_url != row["url"]
        for n, row in mapping.items()
    ):
        raise ContractError("research_report_source_number_mismatch")
    expected = partition(
        report, sources={n: dict(url=s.reported_url, source_id=s.source_id) for n, s in numbered.items()}
    )
    if packet.sections != expected:
        raise ContractError("research_section_partition_mismatch")
    for source in packet.sources:
        if source.document is None:
            continue
        representation = representations[source.representation_ref]
        if representation["source_revision_ref"] != source.source_revision_ref.model_dump(mode="json"):
            raise ContractError("research_source_representation_mismatch")

    def authorize():
        return repo.authorize_runtime(project, ref)

    materials = ResearchMaterials(
        packet,
        ref,
        tuple(documents),
        authorize=authorize,
        document_bindings=directory.bindings if lazy else None,
        preparation=directory.preparation,
    )
    if fixed_ref is not None:
        plan = load_approved_plan(repo, project, ref, packet, fixed_ref)
        materials = replace(materials, fixed=plan, fixed_ref=fixed_ref)
    return materials
