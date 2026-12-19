"""A labelled fictional scene: no paid research and no invented documentary claims."""

from hashlib import sha256

from podgen.persistence.editorial_documents import import_document
from podgen.runtime.editorial.inputs import import_shared
from podgen.writing.prompts.text import text as prompt_text

VERSION = "audition-story/1"
# This date is part of the recorded audition input, independent of the current episode clock.
CUTOFF = "2026-12-02"
TITLE = prompt_text("audition", "story.title")
TEXT = prompt_text("audition", "story.text")


PATH = "audition/story.txt"


def packet(production):
    from podgen.episodes.production.topic import assignment

    a = assignment(production).model_dump(mode="json", exclude={"duration_estimate"})
    a["style_guidance"] = [prompt_text("audition", "story.style_guidance")]
    return dict(
        contract="editorial-input/1",
        assignment=a,
        documents=[
            dict(
                key="story",
                title=TITLE,
                source_path=PATH,
                sha256=sha256(TEXT.encode()).hexdigest(),
                purpose="primary",
            )
        ],
        dossier=dict(
            summary=TEXT,
            summary_support_labels=["K1"],
            throughline_constraints=[prompt_text("audition", "story.constraint")],
            threads=[],
            knowledge_cards=[
                dict(
                    label="K1",
                    title=TITLE,
                    claim=TEXT,
                    context=prompt_text("audition", "story.context"),
                    limitations=[prompt_text("audition", "story.limitation")],
                    excerpts=[dict(text=TEXT, document="story", start=0, end=len(TEXT))],
                )
            ],
        ),
    )


def admit(repo, project, production):
    scope = f"audition:{production.run_id}"
    ref = import_document(repo, project, TEXT.encode(), source_path=PATH, purpose="primary", scope_key=scope)
    return import_shared(repo, project, packet(production), {PATH: ref.model_dump(mode="json")})
