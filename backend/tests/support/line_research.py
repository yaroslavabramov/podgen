"""Shared line research test inputs and helpers."""

import json
from uuid import uuid4

from podgen.persistence.repository import Repository
from podgen.research.hosted.contracts import Approval, LineResearchProfile, ResearchConfig
from podgen.research.hosted.journal import ResearchJournal
from podgen.research.hosted.service import approve, prepare
from podgen.research.line.instructions import BOUND_INSTRUCTIONS as INSTRUCTIONS

PAGES = {
    "https://example.org/a": ("S7", "The poet wrote: Pedicabo ego vos et irrumabo, to answer his critics."),
    "https://example.org/b": ("S8", "Seneca tells that Hostius Quadra used magnifying mirrors."),
}


class Reader:
    def read_many(self, requests, window):
        return [self.read(url, start, window) for url, start in requests]

    def __init__(self):
        self.calls = []

    def read(self, url, start, window):
        self.calls.append(url)
        source_id, text = PAGES[url]
        return dict(status="resolved", source_id=source_id, start=0, end=len(text), text=text)

    def text(self, source_id):
        return next(text for sid, text in PAGES.values() if sid == source_id)

    def source_for(self, url, saved):
        return saved


def message(text, n):
    return dict(
        id=f"resp_{n}",
        status="completed",
        output=[dict(type="message", content=[dict(type="output_text", text=text)])],
        usage=dict(input_tokens=1000, output_tokens=100, input_tokens_details=dict(cached_tokens=0)),
    )


def reading(urls, n):
    calls = [
        dict(
            type="function_call",
            call_id=f"c{n}{i}",
            name="read_url",
            arguments=json.dumps(dict(url=u, start=0)),
        )
        for i, u in enumerate(urls)
    ]
    return dict(
        id=f"resp_{n}",
        status="completed",
        output=[dict(type="web_search_call", status="completed"), *calls],
        usage=dict(input_tokens=1000, output_tokens=50, input_tokens_details=dict(cached_tokens=0)),
    )


class Client:
    def __init__(self, replies, fail_at=None):
        self.replies, self.bodies, self.fail_at = list(replies), [], fail_at

    def create(self, body):
        self.bodies.append(body)
        if self.fail_at is not None and len(self.bodies) == self.fail_at:
            raise RuntimeError("connection lost after submission")
        return self.replies.pop(0)


def make_line(repo, scope):
    project, _ = scope
    journal = ResearchJournal(Repository(repo.database, repo.objects, repo.actor_id), project, uuid4())
    config = ResearchConfig(
        run_id=journal.run_id,
        assignment=dict(user_request="Roman line", output_language="en", scope=dict(source_mode="open_web")),
        instructions=INSTRUCTIONS,
        profile=LineResearchProfile(max_passes=3, min_new_findings=1),
    )
    manifest = prepare(journal, config)
    approve(
        journal,
        Approval(
            request_hash=manifest["request_hash"], reason="fixture", accepts_variable_provider_cost=True
        ),
    )
    return journal


THIRD = json.dumps(dict(findings=[], leads=[dict(description="Lex Scantinia", why_unconfirmed="no page")]))
