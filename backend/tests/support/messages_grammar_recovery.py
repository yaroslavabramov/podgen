"""Shared messages grammar recovery test inputs and helpers."""

from podgen.runtime.editorial.provider_rejections import SCHEMA_MESSAGES as MESSAGES
from tests.support.research_runtime import research_setup

GRAMMAR_ERROR = {"type": "error", "error": {"type": "invalid_request_error", "message": sorted(MESSAGES)[1]}}


def request(monkeypatch):
    journal, profile, limits, corpus = research_setup(monkeypatch)
    body = journal.request(journal.root)
    body["model"] = "claude-opus-5-5"
    body.pop("include", None)
    profile.provider = "anthropic"
    return journal, profile, limits, corpus, body
