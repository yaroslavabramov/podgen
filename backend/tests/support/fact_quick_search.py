"""Shared fact quick search test inputs and helpers."""


def search():
    return dict(
        type="web_search_call",
        id="ws_1",
        status="completed",
        action=dict(
            type="search",
            queries=["original dated record"],
            sources=[dict(type="url", url="https://example.org/original")],
        ),
    )
