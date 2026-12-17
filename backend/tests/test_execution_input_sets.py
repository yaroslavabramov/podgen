"""Writing input scope and immutable source bindings."""

from uuid import uuid4

import pytest

from podgen.domain.contracts.common import RuntimeRef
from podgen.domain.errors import AccessDenied, ContractError
from podgen.persistence.database import query
from podgen.persistence.execution.inputs import bind, normalize
from tests.support.private_journal_core import private as private_fixture

private = private_fixture


@pytest.mark.parametrize(
    "value",
    [
        [],
        [dict(purpose="evaluaton", ref={})],
        [dict(purpose="evaluation", ref=dict(record_id=str(uuid4()), record_kind="invalid"))],
        [
            dict(
                purpose="generation",
                ref=dict(storage_key="x", sha256="0" * 64, byte_length=1, media_type="text/plain"),
                unknown=True,
            )
        ],
    ],
)
def test_roots_are_strict_before_hashing(value):
    with pytest.raises(ContractError):
        normalize(value)


def test_input_extension_keeps_previous_sources_and_run_scope(private):
    from tests.support.private_journal_core import prepare_private

    repo, project, command = private
    other = prepare_private(repo, project)
    ref = RuntimeRef(record_kind="user_input", record_id=uuid4())
    repo.append_runtime(project, ref, dict(text="shared reference"))
    roots = [dict(purpose="generation", ref=ref.model_dump(mode="json"))]
    bound = bind(repo, project, command.run_id, roots)
    assert bind(repo, project, command.run_id, roots) == bound
    with repo.database.read_transaction() as tx:

        def sources(identity):
            return set(
                query(
                    tx,
                    """SELECT identity FROM execution_input_resources
                WHERE project_id=:p AND set_id=:s""",
                    p=project,
                    s=identity,
                ).scalars()
            )

        initial = sources(command.input_set_id)
        assert initial and str(ref.record_id) not in initial
        assert sources(bound["set_id"]) == initial | {str(ref.record_id)}
        assert str(ref.record_id) not in sources(other.input_set_id)


def test_generation_cannot_import_a_private_runtime(private):
    repo, project, command = private
    ref = RuntimeRef(record_kind="user_input", record_id=uuid4())
    repo.append_runtime(project, ref, dict(text="internal"), audience="evaluator")
    bind(repo, project, command.run_id, [dict(purpose="evaluation", ref=ref.model_dump(mode="json"))])
    with pytest.raises(AccessDenied):
        bind(repo, project, command.run_id, [dict(purpose="generation", ref=ref.model_dump(mode="json"))])
