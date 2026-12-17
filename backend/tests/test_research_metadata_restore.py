"""Cold metadata restore bounds full bodies and never replaces fresh authorization."""

import json
from types import SimpleNamespace
from uuid import uuid4

import httpx2
import pytest
from sqlalchemy import event

from podgen.domain.errors import AccessDenied
from podgen.runtime.editorial.contracts import WritingRunCommand, command_payload
from podgen.runtime.editorial.invocation.gateway import ModelGateway
from podgen.runtime.editorial.invocation.research_history import ResearchHistory
from podgen.runtime.editorial.journal import WritingJournal
from podgen.runtime.editorial.profiles import create_profile
from podgen.runtime.models.openai_provider import OpenAIProvider
from tests.authorization_helpers import withdraw_blob
from tests.support.read_authorization import diamond
from tests.support.research_runtime import answer, invoke, research_setup
from tests.support.source_tool_runtime import call, final


def test_cold_restore_reuses_provenance_discards_bodies_and_rechecks_withdrawal(repo, scope):
    project, _ = scope
    provenance, _, blob, _ = diamond(repo, project, depth=3)
    journal = WritingJournal(repo, project)
    profile = create_profile(repo, project, model="gpt-6.1-sol", context_limit=100000).ref
    command = WritingRunCommand(
        run_id=uuid4(),
        project_id=project,
        actor_id=repo.actor_id,
        case_id="metadata",
        author_ref=provenance,
        writer_profile_ref=profile,
        reviewer_profile_ref=profile,
    )
    # Submit a real batch locally so every archived result belongs to a provider receipt.
    with pytest.MonkeyPatch.context() as local:
        memory, model, limits, corpus = research_setup(local)
    journal.create_run(command, dict(memory.snapshot, stages=["draft"], command=command_payload(command)))
    root = journal.prepare(
        command.run_id,
        "draft",
        memory.request(memory.root),
        dict(provenance=provenance.model_dump(mode="json"), profile_ref=profile.model_dump(mode="json")),
    )
    # Exercise restoration of large results in a single window. The local
    # tokenizer sees the complete transcript of twenty synthetic passages.
    model.context_limit = 2_000_000
    limits.max_total_input_tokens = 2_000_000
    full = "FULL DURABLE WORKING STATE " * 10000
    corpus._materials = SimpleNamespace(runtime_admissions=[])
    corpus.refresh = lambda: None
    corpus.execute = lambda name, arguments, **opts: dict(passage=dict(read_id=opts["read_id"], text=full))

    def respond(request):
        body = json.loads(request.content)
        turn = int(body["metadata"]["podgen_source_turn"])
        return answer(body, turn, [final()] if turn else [call(i) for i in range(20)])

    with httpx2.Client(transport=httpx2.MockTransport(respond)) as client:
        gateway = ModelGateway(
            journal, lambda _: OpenAIProvider("local", http_client=client), source_corpus=corpus
        )
        with pytest.MonkeyPatch.context() as local:
            local.setattr(
                journal,
                "event_metadata",
                lambda _: pytest.fail("fresh attempt tried to restore old provider events"),
            )
            local.setattr(
                journal,
                "request_snapshot",
                lambda _: pytest.fail("fresh attempt fetched the request it just published"),
            )
            invoke(gateway, root, model, limits)
        assert not journal.execution.take_first_start(root)

    fetches = []

    def capture(conn, cursor, statement, parameters, context, many):
        if "SELECT payload FROM runtime_records WHERE" in statement:
            fetches.append(parameters)

    event.listen(repo.database.engine, "before_cursor_execute", capture)
    try:
        for metadata in journal.event_metadata([root]):
            assert full not in repr(metadata)
        # Private history projects receipt metadata in SQL without fetching full event bodies.
        assert not fetches
    finally:
        event.remove(repo.database.engine, "before_cursor_execute", capture)
    assert repo._read_authorization.get() is None
    history = ResearchHistory(journal, root)
    assert len(history.receipts) == 20
    assert full not in repr(vars(history))
    assert history.for_call("source_tool_result", 19)[0]["data"]["result"]["passage"]["text"] == full
    withdraw_blob(repo, project, blob)
    with pytest.raises(AccessDenied):
        history.for_call("source_tool_result", 19)
    with pytest.raises(AccessDenied):
        ResearchHistory(journal, root)
