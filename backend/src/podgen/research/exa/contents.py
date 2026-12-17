"""One immutable link selection per research job, shared by dossiers and follow-ups."""

import asyncio
import json
import os
from collections import defaultdict
from decimal import Decimal

from podgen.domain.dispatch import is_hosted, publishing
from podgen.domain.errors import ContractError
from podgen.research.hosted.commission import now
from podgen.research.hosted.receipt import exchanges, metadata, read_body
from podgen.sources.acquisition.batch import run_batch
from podgen.sources.acquisition.service import acquire_source

from .client import KEY, charge
from .pages import Page, allowed_targets, targets, usable_pages

VERSION = "exa-contents/1"
PLAN = "contents:plan"
BATCH_SIZE = 10


def _parse(raw):
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _batches(links):
    targets = list(dict.fromkeys(link["target"] for link in links.values()))
    return [targets[i : i + BATCH_SIZE] for i in range(0, len(targets), BATCH_SIZE)]


def batches(journal, plan):
    if not plan:
        return []
    keys = (f"contents:{i}" for i in range(len(plan["batches"])))
    return [row for row in exchanges(journal, keys) if row[1] is not None]


def costs(journal):
    return cost_summary(batches(journal, journal.get(PLAN)))


def cost_summary(records):
    known = sum(
        (Decimal(str(r["cost_usd"])) for _, _, r in records if r and r["cost_usd"] is not None), Decimal()
    )
    unknown = sum(1 for _, _, r in records if not r or r["cost_usd"] is None)
    return dict(batches=len(records), known_usd=float(known), unpriced_batches=unknown)


class Contents:
    """Runs under the owning research job's lock. Only unresolved URLs enter this loader."""

    def __init__(self, journal, client, guard, fallback=acquire_source, *, source_key):
        self.journal, self.client, self.guard, self.fallback = journal, client, guard, fallback
        self.sources, self.source_key = journal.for_generation(), source_key

    def _check(self):
        self.guard()
        self.sources.authorize(self.source_key)

    async def _plan(self, items):
        links = await targets(items, self._check, batch_size=BATCH_SIZE)
        ordered = {url: links[url] for url in items if url in links}
        plan = dict(contract=VERSION, links=ordered, batches=_batches(ordered))
        self.journal.put(PLAN, plan)
        return plan

    async def _load(self, key, urls, *, recovered):
        body = dict(urls=urls, text=True)
        journal = self.journal
        intent, receipt = key + ":intent", key + ":receipt"
        self.guard()
        with self.sources.read_operation():
            self.sources.authorize(self.source_key)
            saved = self.sources.get_many([intent, receipt])
            if intent in saved:
                if saved[intent]["body"] != body:
                    raise ContractError("exa_contents_binding_changed")
                if receipt not in saved:
                    return {}, None  # Unknown paid outcome. Use native acquisition, never another POST.
                record = saved[receipt]
                data = _parse(read_body(self.sources, key, record))
        if intent not in saved:
            if recovered and is_hosted() and set(urls) != await allowed_targets(urls, self._check):
                # Never edit a pinned batch. Fall back to guarded native acquisition.
                return {}, None
            if not os.getenv(KEY):
                raise ContractError("exa_credential_missing")
            with publishing("exa_contents", f"{journal.run_id}:{key}"):
                journal.put(intent, dict(body=body, created_at=now(), contract=VERSION))
            response = await asyncio.to_thread(self.client.contents, body)
            record = metadata(journal, key, response)
            data = _parse(response.body)
            amount = charge(data) if response.complete and not response.error else None
            record["cost_usd"] = float(amount) if amount is not None else None
            journal.exchange(receipt, record, body=response.body)
        # Capture the charge first, including late responses. Only then may the
        # extracted pages leave this batch, after checking both inputs afresh.
        self.sources.authorize(self.source_key, receipt)
        if not record["complete"] or record["error"] or record["status_code"] != 200:
            return {}, None
        return usable_pages(data, set(urls)), record["received_at"].replace("+00:00", "Z")

    async def acquire_batch(self, items, process, *, documents=None):
        plan = self.sources.get(PLAN)
        recovered = plan is not None
        if plan is None:
            plan = await self._plan(items)
        if plan["contract"] != VERSION:
            raise ContractError("unsupported_contents_plan")
        originals = defaultdict(list)
        for url in items:
            link = plan["links"].get(url)
            originals[link["target"] if link else None].append(url)
        local_slot = asyncio.Lock()

        async def group(items, pages, stamp):
            def transport(url):
                link = plan["links"].get(url)
                row = pages.get(link["target"]) if link else None
                return Page(url, link, row, stamp) if row else None

            if documents is not None and self.fallback is acquire_source:
                # Native acquisition checks the source with the request and
                # checks the episode at the actual fetch and extraction.
                return await documents(items, transport, source_ref=self.sources.ref(self.source_key))

            async def acquire(repo, project, request):
                page = transport(request.url)
                if page is None:
                    self._check()
                    if self.fallback is acquire_source:
                        return await acquire_source(repo, project, request, local_slot=local_slot)
                    return await self.fallback(repo, project, request)
                return await acquire_source(
                    repo, project, request, fetcher=page, extractors=page, local_slot=local_slot
                )

            await run_batch(items, acquire, process)

        for i, urls in enumerate(plan["batches"]):
            selected = [u for target in urls for u in originals[target]]
            if selected:
                pages, stamp = await self._load(f"contents:{i}", urls, recovered=recovered)
                await group(selected, pages, stamp)
        if originals[None]:
            await group(originals[None], {}, None)
