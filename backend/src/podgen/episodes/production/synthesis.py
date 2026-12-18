"""Render episode parts in script order while overlapping provider I/O only."""

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from podgen.domain.dispatch import inherit
from podgen.domain.errors import ContractError
from podgen.runtime.recording.attempts import Submission, finish_sample, start_sample

MAX_IN_FLIGHT = 2


def synthesize(ledger, config, transport, cells, *, repair_reason=None):
    """The caller holds the recording lock. Only this thread writes the journal and ledger."""
    pending = {}
    results = [None] * len(cells)
    index = 0
    error = None
    with ThreadPoolExecutor(max_workers=MAX_IN_FLIGHT, thread_name_prefix="episode-tts") as pool:
        while pending or (error is None and index < len(cells)):
            try:
                can_start = error is None and index < len(cells) and len(pending) < MAX_IN_FLIGHT
                if can_start and not any(f.done() for f in pending):
                    cell = cells[index]
                    reason = _new_retake(ledger, cell, repair_reason)
                    started = start_sample(ledger, cell, config, retake_reason=reason, pending=bool(pending))
                    if isinstance(started, Submission):
                        future = pool.submit(inherit(transport.submit), started.request, started.credential)
                        pending[future] = (index, started)
                        index += 1
                        continue
                    if started is not None:
                        results[index] = _completed(ledger, started, cell, repair_reason)
                        index += 1
                        continue

                # At capacity or waiting for provider usage to release budget.
                done, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in done:
                    position, submission = pending.pop(future)
                    result = finish_sample(ledger, submission, config, future.result())
                    results[position] = _completed(ledger, result, submission.cell, repair_reason)
            except Exception as exc:
                # Stop spending but capture every already authorized reply before propagating the failure.
                if error is None:
                    error = exc
    if error is not None:
        raise error
    return results


def _new_retake(ledger, cell, reason):
    if reason and not any(row["prepared"].get("reason") == reason for row in ledger.rows[cell["cell_id"]]):
        return reason
    return None


def _completed(ledger, result, cell, reason):
    if result.status != "completed":
        raise ContractError("episode_audio_" + result.status)
    if reason is None:
        return result
    # The baseline descriptor always names the original take, even after a repair.
    take = next(
        row["take"] for row in ledger.rows[cell["cell_id"]] if row["prepared"].get("reason") == reason
    )
    repaired = ledger.result(cell, "completed", take=take)
    if repaired.result_ref is None:
        raise ContractError("episode_audio_repair_take_unusable")
    return repaired
