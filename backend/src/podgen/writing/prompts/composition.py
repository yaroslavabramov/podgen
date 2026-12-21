"""Explicit Markdown includes. Text owns wording; Python owns composition and identity."""

import hashlib
from importlib.resources import files
from pathlib import PurePosixPath

from podgen.domain.errors import ContractError

ROLES = {
    "draft": "author",
    "plan": "planner",
    "plan-review": "plan-editor",
    "plan-revise": "plan-revision",
    "reader-review": "{format}/listener-review",
    "fact-review": "fact-review",
    "dual-revise": "{format}/author-revision",
    "revision-verification": "{format}/revision-verification",
    "fact-verification": "fact-verification",
    "anchor-repair": "anchor-repair",
    "reader-link-repair": "reader-link-repair",
}
ORDINARY = {"draft", "plan", "plan-review", "plan-revise"}


def read(path):
    name = PurePosixPath(path)
    if name.is_absolute() or ".." in name.parts or not name.parts:
        raise ContractError("invalid_writing_prompt_path")
    from .snapshot import current

    snapshot = current()
    key = path
    if snapshot is not None and key in snapshot:
        return snapshot[key]
    text = files("podgen.writing.prompts").joinpath("current", *name.parts).read_bytes().decode("utf-8")
    if snapshot is not None:
        snapshot[key] = text
    return text


def render(path, *, format="solo", **options):
    from .markdown import render as compose

    if format not in ("solo", "dialogue"):
        raise ContractError("unsupported_writing_prompt_context")
    context = dict(format=format, sectioned=format == "solo")
    return compose(path, dict(context, **options), read)


def identity(role, body):
    prefix = "whole-episode-a" if role in ORDINARY else role
    return prefix + "/sha256:" + hashlib.sha256(body.encode("utf-8")).hexdigest()


def body(role, format="solo"):
    if role not in ROLES:
        raise ValueError("unknown_writing_prompt_role")
    return render(ROLES[role].format(format=format) + ".md", format=format)
