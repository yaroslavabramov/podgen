"""Isolated December 14 planner test. Keep the production question engine and add literal lookup."""

import re
from copy import deepcopy


def split(req):
    req = deepcopy(req)
    name = "search_by_meaning"
    literal = "find_in_sources"
    req["instructions"] = (
        req["instructions"]
        .replace(
            "use `search_sources` to investigate the specific question",
            "use `search_by_meaning` or `find_in_sources` to investigate the specific question",
        )
        .replace(
            "Use search_sources and read_source",
            "Use search_by_meaning, find_in_sources and read_source",
        )
    )
    semantic = req["tools"][0]
    assert semantic["name"] == "search_sources"
    semantic["name"] = name
    semantic["description"] = (
        (
            "Find passages that answer a question even when they use different wording or another language. Ask one focused question in a full sentence. Use find_in_sources for literal wording. Search previews "
            + semantic["description"].split("Search previews ", 1)[1]
        )
        .replace("keep query and within", "keep question and within")
        .replace("A rephrased query", "A rephrased question")
    )
    params = semantic["parameters"]
    fields = params["properties"]
    params["title"] = "MeaningSearch"
    fields.pop("query")
    fields["question"] = {
        "type": "string",
        "description": "One complete natural-language question about the information you need. Use the language most likely to match the sources. Up to 1000 characters and 128 model tokens.",
    }
    params["properties"] = {
        k: fields[k]
        for k in ("question", "within", "offset", "aliases_of", "result_version")
    }
    params["required"] = list(params["properties"])
    props = {
        "phrase": {
            "type": "string",
            "description": "One name, number, word or contiguous phrase as it may appear in a source. Omit surrounding quotation marks. Up to 300 characters.",
        },
        "within": deepcopy(fields["within"]),
        "offset": deepcopy(fields["offset"]),
    }
    exact = {
        "type": "function",
        "name": literal,
        "description": "Locate literal occurrences in retained documents, ignoring case and whitespace differences. Results are in document order. Use the same phrase and scope with next_offset for more. Open passages with read_source to check context.",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": props,
            "required": list(props),
        },
        "strict": True,
    }
    req["tools"].insert(1, exact)
    for tool in req["tools"]:
        if tool["name"] == "read_source":
            tool["parameters"]["properties"]["source_id"]["description"] = (
                "Readable S identifier from list_sources, search_by_meaning or find_in_sources."
            )
    assert not re.search(r"\bsearch_sources\b", str(req))
    return req


def find_in_sources(corpus, phrase, within, offset):
    from podgen.persistence.source_reading import read_sources

    if not phrase.strip() or len(phrase) > 300 or offset < 0:
        return {"error": "invalid_phrase_or_offset"}
    if within is None:
        ids = list(corpus.documents)
    elif within in corpus.documents:
        ids = [within]
    elif within in corpus.cards:
        ids = list(dict.fromkeys(sid for sid, _, _ in corpus.cards[within]))
    else:
        return {"error": "unknown_source_or_material"}
    corpus.retrieval.index.check_access()
    matcher = re.compile(
        r"\s+".join(re.escape(t) for t in phrase.split()), re.IGNORECASE
    )
    hits = []
    seen = 0
    for start in range(0, len(ids), 12):
        group = ids[start : start + 12]
        with read_sources([corpus.documents[s] for s in group]):
            for sid in group:
                text = str(corpus.documents[sid].text)
                for match in matcher.finditer(text):
                    seen += 1
                    if seen <= offset:
                        continue
                    if len(hits) == 6:
                        return {"hits": hits, "next_offset": offset + 6}
                    pos = match.start()
                    left = max(0, pos - 90)
                    right = min(len(text), match.end() + 150)
                    hits.append(
                        {
                            "source_id": sid,
                            "start": pos,
                            "end": match.end(),
                            "read_start": max(0, pos - 200),
                            "preview": text[left:right],
                            "preview_start": left,
                            "preview_end": right,
                        }
                    )
    return {"hits": hits, "next_offset": None}
