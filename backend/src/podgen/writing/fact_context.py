"""Production-only evidence views from the complete, frozen editorial materials."""

from .card_catalog import card_id
from .source_bibliography import bibliography as bibliography


def research_cautions(packet):
    if packet.contract == "research-editorial-input/1":
        return [
            dict(note=note, source_id=source.source_id)
            for source in packet.sources
            for note in source.limitations
        ]
    notes = {}
    for card in packet.dossier.knowledge_cards:
        for text in card.limitations:
            value = notes.setdefault(text, dict(note=text, supports=[]))
            identity = card_id(packet, card)
            if identity not in value["supports"]:
                value["supports"].append(identity)
    for text in packet.dossier.throughline_constraints:
        notes.setdefault(text, dict(note=text, supports=[]))["dossier_wide"] = True
    return list(notes.values())


def evidence_views(packet):
    documents = {source.key: source for source in packet.documents}
    primary, context = {}, {}
    for card in packet.dossier.knowledge_cards:
        for excerpt in card.excerpts:
            source = documents[excerpt.document]
            target = primary if source.purpose == "primary" else context
            row = target.setdefault(
                (excerpt.document, excerpt.start, excerpt.end),
                dict(source=source.title, text=excerpt.text, supports=[]),
            )
            identity = card_id(packet, card)
            if identity not in row["supports"]:
                row["supports"].append(identity)
    return list(primary.values()), list(context.values())


def evidence_for_materials(materials):
    """The same canonical packet rows supply delivery and lossless audit-memory matching."""
    if materials.packet.contract == "research-editorial-input/1":
        return [], []
    from .source_signatures import signature_evidence

    primary, context = evidence_views(materials.packet)
    primary.extend(signature_evidence(materials))
    return primary, context
