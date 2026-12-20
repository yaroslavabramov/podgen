"""Production-only evidence views from the complete, frozen research materials."""


def research_cautions(packet):
    return [
        dict(note=note, source_id=source.source_id)
        for source in packet.sources
        for note in source.limitations
    ]
