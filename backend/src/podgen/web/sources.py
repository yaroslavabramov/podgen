"""Public source catalog: retained titles, resolved origins and acquisition state."""

import re
from uuid import UUID

from podgen.domain.contracts.common import RuntimeRef
from podgen.research.hosted.journal import ResearchJournal
from podgen.sources.acquisition.network import validate_destination


def origin_url(value):
    # Reader representations keep the original URI in the path.
    prefix = "https://r.jina.ai/"
    return (
        value[len(prefix) :]
        if value.startswith(prefix) and value[len(prefix) :].startswith(("http://", "https://"))
        else value
    )


def sources(repo, project, row):
    ref = row["progress"].get("materials_ref")
    if ref:
        packet = repo.get_runtime(project, RuntimeRef.model_validate(ref))["content"]
        records = packet["sources"]
    else:
        records = []
        for identity in row["progress"].get("research_jobs", []):
            result = ResearchJournal(repo, project, UUID(identity)).get("result")
            if result:
                records.extend(
                    dict(reported_url=s["url"], title=s.get("title"), status="not_acquired")
                    for s in result["material"]["reported_sources"]
                )
    values = {}
    for source in records:
        # Reports can include unacquired, malformed links. Never resolve a
        # destination while browsing or turn a non-web scheme into a hyperlink.
        raw = source.get("resolved_url") or source.get("reported_url")
        if not isinstance(raw, str) or re.search(r"[\s\x00-\x1f\x7f\\]", raw):
            continue
        url = origin_url(raw)
        try:
            domain = validate_destination(url)
        except ValueError:
            continue
        label = source.get("reported_label") or ""
        if domain == "vertexaisearch.cloud.google.com" and re.fullmatch(
            r"[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", label
        ):
            domain = label
        title = source.get("title") or source.get("reported_label") or domain
        if title.startswith(("http://", "https://")) or title.casefold().strip() in {
            "content",
            "index",
            "untitled",
            "document",
            "download",
        }:
            title = domain
        value = dict(
            title=title, url=url, domain=domain, status=source["status"], coverage=source.get("coverage")
        )
        if url not in values or values[url]["status"] in ("unavailable", "not_acquired"):
            values[url] = value
    return dict(sources=list(values.values()))
