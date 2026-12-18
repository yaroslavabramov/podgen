"""Exact attributed excerpts behind the knowledge cards the author receives."""


def card_source_passages(card, documents):
    return [dict(source=documents[excerpt.document].title, text=excerpt.text) for excerpt in card.excerpts]
