"""Resolve Gemini citation URLs and pass Exa extracts through the normal acquisition pipeline."""

import asyncio
from itertools import batched
from urllib.parse import urljoin, urlsplit

import httpx

from podgen.domain.acquisition import FetchedDocument
from podgen.domain.dispatch import before_external
from podgen.research.hosted.corpus_acquisition import canonical_url
from podgen.sources.acquisition.http import HttpSourceFetcher
from podgen.sources.acquisition.network import GuardedTransport, _check_ssrf
from podgen.sources.extraction.contracts import ExtractedDocument
from podgen.sources.extraction.extract import DocumentExtractors
from podgen.sources.extraction.quality import assess_web_fetch_health

GEMINI_REDIRECT = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/"


async def targets(urls, guard, *, batch_size):
    """Resolve only Google's public citation hop. Never forward opaque redirect tokens to Exa."""
    links = {}
    slots = asyncio.Semaphore(5)

    async def resolve(url):
        if not canonical_url(url):
            return
        async with slots:
            try:
                await asyncio.to_thread(_check_ssrf, url)
                if urlsplit(url).hostname != "vertexaisearch.cloud.google.com":
                    links[url] = dict(target=url, redirects=[])
                    return
                if not url.startswith(GEMINI_REDIRECT):
                    return
            except (ValueError, OSError):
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
                    await asyncio.to_thread(_check_ssrf, target)
                    hop = dict(
                        url=url,
                        status=response.status_code,
                        location=location,
                        resolved_target=target,
                        headers={"location": location},
                    )
                    links[url] = dict(target=target, redirects=[hop])
            except (ValueError, httpx.HTTPError, OSError):
                return  # The native acquisition still owns this URL.

    async with httpx.AsyncClient(transport=GuardedTransport(), timeout=15, trust_env=False) as client:
        for group in batched(urls, batch_size):
            # DNS resolution can precede any paid request or citation redirect.
            guard()
            tasks = [asyncio.create_task(resolve(url)) for url in group]
            try:
                await asyncio.gather(*tasks)
            finally:
                # Keep the original dispatch/pause exception at the episode boundary.
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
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
