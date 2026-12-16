"""Resolve Gemini citation URLs and pass Exa extracts through the normal acquisition pipeline."""

import asyncio
from itertools import batched
from urllib.parse import urljoin, urlsplit

import httpx

from podgen.domain.acquisition import FetchedDocument
from podgen.domain.dispatch import before_external, check_hosted_grant, is_hosted
from podgen.research.hosted.corpus_acquisition import canonical_url
from podgen.sources.acquisition.http import HttpSourceFetcher
from podgen.sources.acquisition.network import GuardedTransport, _check_ssrf, validate_destination
from podgen.sources.extraction.contracts import ExtractedDocument
from podgen.sources.extraction.extract import DocumentExtractors
from podgen.sources.extraction.quality import assess_web_fetch_health

GEMINI_REDIRECT = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/"
_LOOKUPS = 5


async def _public(url):
    try:
        await asyncio.to_thread(_check_ssrf, url)
        return True
    except (ValueError, OSError):
        return False


async def allowed_targets(urls, guard):
    """Validate every URL, then authorize and resolve up to five distinct hosts at a time."""
    by_host = {}
    for url in urls:
        try:
            host = validate_destination(url)
        except ValueError:
            continue
        by_host.setdefault(host, []).append(url)
    allowed = set()
    for group in batched(by_host.values(), _LOOKUPS):
        guard()
        check_hosted_grant("source_fetch", "citation-dns")
        checks = await asyncio.gather(*(_public(aliases[0]) for aliases in group))
        for aliases, ok in zip(group, checks, strict=True):
            if ok:
                allowed.update(aliases)
    return allowed


async def targets(urls, guard, *, batch_size):
    """Resolve only Google's public citation hop. Never forward opaque redirect tokens to Exa."""
    links = {}
    hosted = is_hosted()
    slots = asyncio.Semaphore(_LOOKUPS)

    async def resolve(url):
        async with slots:
            if not hosted and not await _public(url):
                return
            if urlsplit(url).hostname != "vertexaisearch.cloud.google.com":
                links[url] = dict(target=url, redirects=[])
                return
            if not url.startswith(GEMINI_REDIRECT):
                return
            guard()
            before_external("research_citation_redirect", url)
            try:
                async with client.stream("GET", url) as response:
                    location = response.headers.get("location")
                    if not response.is_redirect or not location:
                        return
                    target = canonical_url(urljoin(url, location))
                    if not target or urlsplit(target).hostname == "vertexaisearch.cloud.google.com":
                        return
                    hop = dict(
                        url=url,
                        status=response.status_code,
                        location=location,
                        resolved_target=target,
                        headers={"location": location},
                    )
                    link = dict(target=target, redirects=[hop])
                    if hosted:
                        pending[url] = link
                    elif await _public(target):
                        links[url] = link
            except (ValueError, httpx.HTTPError, OSError):
                return  # The native acquisition still owns this URL.

    async with httpx.AsyncClient(transport=GuardedTransport(), timeout=15, trust_env=False) as client:
        for group in batched(urls, batch_size):
            pending = {}
            candidates = [url for url in group if canonical_url(url)]
            if hosted:
                allowed = await allowed_targets(candidates, guard)
                candidates = [url for url in candidates if url in allowed]
            else:
                guard()
            tasks = [asyncio.create_task(resolve(url)) for url in candidates]
            try:
                await asyncio.gather(*tasks)
            finally:
                # Keep the original dispatch/pause exception at the episode boundary.
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
            if pending:
                allowed = await allowed_targets((link["target"] for link in pending.values()), guard)
                links.update((url, link) for url, link in pending.items() if link["target"] in allowed)
    return links


def usable_pages(response, requested):
    """Bind by reported identity, never by the order of a partial batch."""
    pages = {}
    rows = response.get("results")
    for row in rows if isinstance(rows, list) else ():
        if not isinstance(row, dict) or not isinstance(row.get("url"), str):
            continue
        url = canonical_url(row["url"])
        text = row.get("text")
        if url not in requested or not isinstance(text, str):
            continue
        if assess_web_fetch_health(text, min_chars=100).state == "ok":
            pages[url] = row
    return pages


class Page:
    def __init__(self, url, link, row, timestamp):
        self.url, self.link, self.row, self.timestamp = url, link, row, timestamp

    async def fetch(self, url, profile, *, headers=None):
        if url != self.url:
            return await HttpSourceFetcher().fetch(url, profile, headers=headers)
        return FetchedDocument(
            url,
            self.link["target"],
            self.link["redirects"],
            200,
            {"content-type": "text/plain; charset=utf-8"},
            self.row["text"].encode(),
            self.timestamp,
            "connector",
            ["exa_contents_extracted_text", "coverage_not_guaranteed"],
        )

    async def extract(self, document, profile, *, role="original"):
        if document.acquisition_kind != "connector":
            return await DocumentExtractors().extract(document, profile, role=role)
        title = self.row.get("title")
        return ExtractedDocument(
            document.body.decode(),
            "exa-contents",
            "1",
            title=title if isinstance(title, str) and title else None,
            coverage="unknown",
        )
