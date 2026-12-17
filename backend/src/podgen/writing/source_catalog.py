"""Document identities, material references and exact passages used in review and revision."""

from dataclasses import dataclass
from hashlib import sha256

from podgen.domain.errors import ContractError

MAX_EXPLICIT_CHARS = 9600


@dataclass(frozen=True)
class Source:
    title: str
    text: str
    digest: str


def _same_document(left, right):
    if left == right:
        return bool(left)
    from podgen.research.hosted.urls import document_url

    try:
        return document_url(left) == document_url(right)
    except (ValueError, ContractError):
        return False


class SourceCatalog:
    def __init__(self, materials, *, fact_input_mode=None):
        from podgen.writing.research_materials.fact_source_mode import validate

        self._execution = None
        self.fact_input_mode = validate(fact_input_mode)
        if (
            self.fact_input_mode is not None
            and getattr(materials.packet, "contract", None) != "research-editorial-input/1"
        ):
            raise ContractError("fact_source_only_requires_research_materials")
        loaded = {doc.path: doc for doc in materials.documents}
        self.documents = {}
        # Excerpts have exact offsets. A whole source has an open end until
        # the requested page needs its verified Unicode length.
        self.cards: dict[str, list[tuple[str, int, int | None]]] = {}
        source_ids = {}
        self.research_materials = None
        self.material_resolver = None
        self.supplemental_reports = {}
        self.admission_catalog = {}
        self._materials = materials
        if getattr(materials.packet, "contract", None) == "research-editorial-input/1":
            from podgen.writing.research_materials.tools import initialize

            if self.fact_input_mode is not None:
                from podgen.writing.research_materials.fact_source_mode import initialize
            initialize(self, materials, Source)
        else:
            for source in materials.packet.documents:
                if source.purpose != "primary":
                    continue
                doc = loaded.get(source.source_path)
                if (
                    doc is None
                    or doc.sha256 != source.sha256
                    or sha256(doc.text.encode()).hexdigest() != source.sha256
                ):
                    raise ContractError("source_tool_frozen_document_mismatch")
                key = f"S{len(self.documents) + 1}"
                source_ids[source.key] = key
                self.documents[key] = Source(source.title, doc.text, doc.sha256)
            for card_number, card in enumerate(materials.packet.dossier.knowledge_cards, 1):
                self.cards[f"M{card_number}"] = list(
                    dict.fromkeys(
                        (source_ids[e.document], e.start, e.end)
                        for e in card.excerpts
                        if e.document in source_ids
                    )
                )

        for admission in getattr(materials, "runtime_admissions", ()):
            self._include(admission)

    def _include(self, admission):
        admission.check_identity()
        report = admission.catalog.get("kind") == "research_report"
        if report and self.fact_input_mode is not None:
            return
        target = self.supplemental_reports if report else self.documents
        import re

        if not re.fullmatch(r"X[1-9]\d*" if report else r"S[1-9]\d*", admission.source_id):
            raise ContractError("source_admission_identifier_invalid")
        value = Source(admission.title, admission.text, admission.sha256)
        if admission.source_id in target and (
            target[admission.source_id].digest,
            target[admission.source_id].title,
        ) != (value.digest, value.title):
            raise ContractError("source_admission_binding_changed")
        target[admission.source_id] = value
        self.admission_catalog[admission.source_id] = admission.catalog
        if not report and self.research_materials is not None:
            reported_url = admission.catalog.get("reported_url")
            aliases = {
                key
                for key, source in self.research_sources.items()
                if reported_url and _same_document(source.reported_url, reported_url)
            }
            for alias, section in self.research_sections.items():
                if aliases & {item.source_id for item in section.occurrences} and admission.source_id not in {
                    key for key, _, _ in self.cards[alias]
                }:
                    self.cards[alias].append((admission.source_id, 0, None))

    def _authorize_materials(self):
        if self._execution is not None:
            store, run_id = self._execution
            return store.authorize_inputs(run_id, action=True)
        if self.research_materials is not None and self.research_materials.authorize is not None:
            return self.research_materials.authorize()

    def locate(self, locator):
        """Open a persisted read in this packet; reject a locator that belongs to another source."""
        self._authorize_materials()
        try:
            key, fingerprint, start, end = locator.split(":")
            doc = self.documents[key]
            start, end = int(start), int(end)
        except (KeyError, ValueError) as error:
            raise ContractError("unknown_source_read_locator") from error
        if (
            doc.digest != fingerprint
            or not 0 <= start < end <= len(doc.text)
            or end - start > MAX_EXPLICIT_CHARS
        ):
            raise ContractError("invalid_source_read_locator")
        return dict(source=doc.title, source_id=key, start=start, end=end, text=doc.text[start:end])
