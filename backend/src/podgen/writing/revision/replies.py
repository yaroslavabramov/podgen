"""A reply opening may be repaired only together with its preceding turn."""

from .buffers import deletion_buffer, visible_range
from .contexts import source_contexts


def offer_replies(script, catalog, sequences):
    turns = script["utterances"]
    direct = [row for row in catalog if row["kind"] == "text"]
    setups = {row["utterance_index"] for row in direct}
    setups.update(row["end"] - 1 for row in sequences)
    covered = {(row["utterance_index"], row["start"], row["end"]) for row in direct}
    number = len(direct)
    for setup in sorted(setups):
        index = setup + 1
        if index == len(turns) or turns[index]["speaker"] == turns[setup]["speaker"]:
            continue
        reply = turns[index]
        text = reply["text"]
        opening = next(iter(source_contexts(text)), (0, len(text)))
        start, end = visible_range(text, *opening)
        if (index, start, end) in covered:
            continue
        number += 1
        catalog.append(
            dict(
                target_id=f"T{number}",
                kind="text",
                utterance_index=index,
                speaker=reply["speaker"],
                start=start,
                end=end,
                quote=text[start:end],
                delete=deletion_buffer(text, start, end),
                basis=["dialogue.reply"],
                reply_to=setup,
            )
        )


def validate_replies(edits, offered, spans):
    required, changed = set(), set()
    for edit in edits:
        target = offered[edit.target_id]
        if "reply_to" in target:
            required.add(target["reply_to"])
        elif target["kind"] == "text":
            changed.add(target["utterance_index"])
    if any(not any(start <= i < end for start, (end, _) in spans.items()) for i in required - changed):
        raise ValueError("revision_reply_requires_setup_edit")
