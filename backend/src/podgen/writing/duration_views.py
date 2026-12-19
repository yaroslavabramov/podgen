"""Text-length estimates for planning, writing and pre-synthesis decisions.

The Russian solo reference is rounded from three local macOS Milena/130 readings
of one episode: 2216/1204.895, 2310/1255.410, 2466/1333.313 words/seconds.
Counting is whitespace tokens in utterance text, excluding speaker labels. This
calibration is not evidence for other voices, delivery styles, languages or dialogue.
"""

from math import ceil

from podgen.writing.prompts.text import text as prompt_text

REFERENCE_WPM = 110


def word_count(script):
    return sum(len(row["text"].split()) for row in script["utterances"])


def duration_context(assignment, script=None, *, include_requested=True):
    language = assignment.output_language.lower().replace("_", "-").split("-")[0]
    words = word_count(script) if script is not None else None
    current = None
    if script is not None:
        current = (
            dict(word_count=words)
            if language in ("ru", "en")
            else dict(character_count=sum(len(row["text"]) for row in script["utterances"]))
        )
    result = dict(current_text=current, audio_measured=False)
    if include_requested:
        result["requested"] = assignment.duration.model_dump(mode="json")
    reference = getattr(assignment, "duration_estimate", None)
    if reference is not None:
        duration = assignment.duration
        result.update(
            estimated_word_target=reference.words_for(duration.target_seconds),
            estimated_word_range=dict(
                min=reference.words_for(duration.min_seconds), max=reference.words_for(duration.max_seconds)
            ),
            estimate_basis=prompt_text("role-views", "duration.voice_estimate_basis"),
        )
        if words is not None:
            result["estimated_current_seconds"] = reference.seconds_for(words)
        return result
    if language == "ru" and assignment.format == "solo":
        duration = assignment.duration
        result.update(
            estimated_word_target=duration.target_seconds * REFERENCE_WPM // 60,
            estimated_word_range=dict(
                min=duration.min_seconds * REFERENCE_WPM // 60, max=duration.max_seconds * REFERENCE_WPM // 60
            ),
            estimate_basis=prompt_text("role-views", "duration.reference_estimate_basis"),
        )
        if words is not None:
            result["estimated_current_seconds"] = ceil(words * 60 / REFERENCE_WPM)
    return result


def solo_budget(assignment):
    """Pin the production brief once. An estimate is unavailable for some languages."""
    if assignment.format != "solo":
        return None
    context = duration_context(assignment)
    if "estimated_word_range" not in context:
        return None
    return dict(
        minimum_words=context["estimated_word_range"]["min"],
        target_words=context["estimated_word_target"],
    )


def shortfall(budget, script):
    if budget and (words := word_count(script)) < budget["minimum_words"]:
        return dict(**budget, current_words=words)
    return None


def pace_acts(story, context):
    """Use the approved time proportions, including the opening and closing once."""
    target = context.get("estimated_word_target")
    if not target or not story or not story.get("acts"):
        return
    acts = story["acts"]
    ranges = [act["estimated_seconds_range"] for act in acts]
    weights = [span["min_seconds"] + span["max_seconds"] for span in ranges]
    total = sum(weights)
    if not total:
        return
    elapsed = allocated = 0
    for act, weight in zip(acts, weights, strict=True):
        elapsed += weight
        through = (target * elapsed + total // 2) // total
        act["suggested_words"] = through - allocated
        allocated = through
