"""One immutable link selection per research job, shared by dossiers and follow-ups."""

import asyncio
import json
import os
from collections import defaultdict
from decimal import Decimal

from podgen.domain.errors import ContractError
from podgen.research.hosted.commission import now
from podgen.research.hosted.receipt import capture, read_body
from podgen.runtime.dispatch import before_external
from podgen.sources.acquisition.batch import run_batch
from podgen.sources.acquisition.service import acquire_source

from .client import KEY, charge
from .pages import Page, targets, usable_pages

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


def batches(journal):
    plan = journal.get(PLAN)
    if not plan:
        return []
    keys = [f"contents:{i}" for i in range(len(plan["batches"]))]
    saved = journal.get_many([k + suffix for k in keys for suffix in (":intent", ":receipt")])
    return [(k, saved[k + ":intent"], saved.get(k + ":receipt")) for k in keys if k + ":intent" in saved]


def costs(journal):
    records = batches(journal)
    known = sum(
        (Decimal(str(r["cost_usd"])) for _, _, r in records if r and r["cost_usd"] is not None), Decimal()
    )
    unknown = sum(1 for _, _, r in records if not r or r["cost_usd"] is None)
    return dict(batches=len(records), known_usd=float(known), unpriced_batches=unknown)


class Contents:
    """Runs under the owning research job's lock. Only unresolved URLs enter this loader."""

    def __init__(self, journal, client, guard, fallback=acquire_source):
        self.journal, self.client, self.guard, self.fallback = journal, client, guard, fallback

    async def _load(self, key, urls):
        body = dict(urls=urls, text=True)
        journal = self.journal
        intent, receipt = key + ":intent", key + ":receipt"
        saved = journal.get_many([intent, receipt])
        if intent in saved:
            if saved[intent]["body"] != body:
                raise ContractError("exa_contents_binding_changed")
            if receipt not in saved:
                return {}, None  # Unknown paid outcome. Use native acquisition, never another POST.
            record = saved[receipt]
            data = _parse(read_body(journal, key, record))
        else:
            if not os.getenv(KEY):
                raise ContractError("exa_credential_missing")
            self.guard()
            before_external("exa_contents", str(journal.run_id))
            journal.put(intent, dict(body=body, created_at=now(), contract=VERSION))
            response = await asyncio.to_thread(self.client.contents, body)
            record = capture(journal, key, response)
            data = _parse(response.body)
            amount = charge(data) if response.complete and not response.error else None
            record["cost_usd"] = float(amount) if amount is not None else None
            journal.put(receipt, record)
        if not record["complete"] or record["error"] or record["status_code"] != 200:
            return {}, None
        return usable_pages(data, set(urls)), record["received_at"].replace("+00:00", "Z")

    async def acquire_batch(self, items, process):
        plan = self.journal.get(PLAN)
        if plan is None:
            links = await targets(items, self.guard)
            ordered = {url: links[url] for url in items if url in links}
            plan = dict(contract=VERSION, links=ordered, batches=_batches(ordered))
            self.journal.put(PLAN, plan)
        if plan["contract"] != VERSION:
            raise ContractError("unsupported_contents_plan")
        originals = defaultdict(list)
        for url in items:
            link = plan["links"].get(url)
            originals[link["target"] if link else None].append(url)
        local_slot = asyncio.Lock()
        for i, urls in enumerate(plan["batches"]):
            group = [u for target in urls for u in originals[target]]
            if not group:
                continue
            pages, stamp = await self._load(f"contents:{i}", urls)

            async def acquire(repo, project, request, *, pages=pages, stamp=stamp):
                link = plan["links"][request.url]
                row = pages.get(link["target"])
                if not row:
                    if self.fallback is acquire_source:
                        return await acquire_source(repo, project, request, local_slot=local_slot)
                    return await self.fallback(repo, project, request)
                page = Page(request.url, link, row, stamp)
                return await acquire_source(
                    repo, project, request, fetcher=page, extractors=page, local_slot=local_slot
                )

            await run_batch(group, acquire, process)
        if originals[None]:
            await run_batch(originals[None], self.fallback, process)
