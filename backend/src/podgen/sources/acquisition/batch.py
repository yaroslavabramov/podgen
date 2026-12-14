"""Bounded downloads with one local browser/extractor slot per operation."""

import asyncio
from functools import partial

from .service import acquire_source

# Each active acquisition holds a database lock connection and may retain a full body.
DOCUMENT_WORKERS = 3


async def run_batch(items, acquire, process):
    batch = getattr(acquire, "acquire_batch", None)
    if batch is not None:
        return await batch(items, process)
    if acquire is acquire_source:
        acquire = partial(acquire_source, local_slot=asyncio.Lock())
    pending = iter(items)
    failure = None

    async def worker():
        nonlocal failure
        while failure is None:
            item = next(pending, None)
            if item is None:
                return
            try:
                await process(item, acquire)
            except asyncio.CancelledError as error:
                if failure is None:
                    failure = error
                raise
            except Exception as error:
                # Stop admitting work. Let active documents finish journalling before releasing the run lock.
                if failure is None:
                    failure = error

    async with asyncio.TaskGroup() as group:
        for _ in range(min(DOCUMENT_WORKERS, len(items))):
            group.create_task(worker())
    if failure is not None:
        raise failure
