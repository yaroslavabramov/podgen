"""Exact evidence binding for script checks and historical research jobs."""

import re


def normalized(text):
    return re.sub(r"[\W_]+", "", text.casefold())


def locate(quote, text):
    """Exact character range of a quotation matched after normalization, or None."""
    wanted = normalized(quote)
    if not wanted:
        return None
    positions, letters = [], []
    for match in re.finditer(r"[^\W_]", text):
        folded = match.group().casefold()
        # casefold can expand a character; every produced character maps to its source.
        positions.extend([match.start()] * len(folded))
        letters.append(folded)
    found = "".join(letters).find(wanted)
    if found < 0:
        return None
    return positions[found], positions[found + len(wanted) - 1] + 1


def verify(parsed, reads, reader, known):
    seen = {(normalized(f["quote"]), f["source_id"]) for f in known}
    accepted, rejected = [], []
    for item in parsed.get("findings", []):
        if not isinstance(item, dict):
            rejected.append(dict(reason="incomplete_finding"))
            continue
        fields = {k: item.get(k) for k in ("title", "what", "significance", "url", "quote")}
        if not all(isinstance(v, str) and v.strip() for v in fields.values()):
            rejected.append(dict(fields, reason="incomplete_finding"))
            continue
        source_id = reads.get(fields["url"])
        if source_id is None:
            rejected.append(dict(fields, reason="url_not_read"))
            continue
        quote = normalized(fields["quote"])
        span = locate(fields["quote"], reader.text(source_id))
        if span is None:
            rejected.append(dict(fields, source_id=source_id, reason="quote_not_in_read_text"))
            continue
        if (quote, source_id) in seen:
            continue
        seen.add((quote, source_id))
        accepted.append(dict(fields, source_id=source_id, start=span[0], end=span[1]))
    leads = [
        dict(description=row["description"], why_unconfirmed=row.get("why_unconfirmed", ""))
        for row in (parsed.get("leads") if isinstance(parsed.get("leads"), list) else [])
        if isinstance(row, dict) and isinstance(row.get("description"), str)
    ]
    return accepted, rejected, leads
