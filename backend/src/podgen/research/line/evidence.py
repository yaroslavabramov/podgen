"""Bind a proposed quotation to a retained document and its character offsets."""

import json
import re

from podgen.domain.errors import ContractError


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


def output_text(response):
    return "".join(
        part.get("text", "")
        for item in response.get("output", [])
        if item.get("type") == "message"
        for part in item.get("content", [])
        if part.get("type") == "output_text"
    )


def parse_output(text):
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ContractError("line_research_output_not_json")
    value = json.loads(text[start : end + 1])
    if not isinstance(value, dict) or not isinstance(value.get("findings"), list):
        raise ContractError("line_research_output_invalid")
    return value


def literal_span(quote, text):
    """Allow whitespace changes in extracted text. Retain original punctuation and spelling."""
    words = quote.split()
    if not words or not normalized(quote):
        return None
    match = re.search(r"\s+".join(map(re.escape, words)), text)
    return match.span() if match else None


FINDING_FIELDS = ("title", "what", "significance", "url", "quote")


def fields_for(item):
    if isinstance(item, dict):
        fields = {k: item.get(k) for k in FINDING_FIELDS}
        if all(isinstance(v, str) and v.strip() for v in fields.values()):
            return fields
    return None


def verify(parsed, reads, reader, known, *, literal=False):
    seen = {(normalized(f["quote"]), f["source_id"]) for f in known}
    accepted, rejected = [], []
    for item in parsed.get("findings", []):
        fields = fields_for(item)
        if fields is None:
            partial = {k: item.get(k) for k in FINDING_FIELDS} if isinstance(item, dict) else {}
            rejected.append(dict(partial, reason="incomplete_finding"))
            continue
        source_id = reads.get(fields["url"])
        if source_id is None:
            rejected.append(dict(fields, reason="source_unavailable" if literal else "url_not_read"))
            continue
        quote = normalized(fields["quote"])
        text = reader.text(source_id)
        span = (literal_span if literal else locate)(fields["quote"], text)
        if span is None:
            rejected.append(dict(fields, source_id=source_id, reason="quote_not_in_read_text"))
            continue
        if (quote, source_id) in seen:
            continue
        seen.add((quote, source_id))
        if literal:
            fields["quote"] = text[span[0] : span[1]]
        accepted.append(dict(fields, source_id=source_id, start=span[0], end=span[1]))
    leads = [
        dict(description=row["description"], why_unconfirmed=row.get("why_unconfirmed", ""))
        for row in (parsed.get("leads") if isinstance(parsed.get("leads"), list) else [])
        if isinstance(row, dict) and isinstance(row.get("description"), str)
    ]
    return accepted, rejected, leads
