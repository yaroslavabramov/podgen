"""Stop a saved role at the production dispatch boundary, before submission."""

from contextlib import contextmanager

import pytest

from podgen.domain.dispatch import DispatchStopped, bind
from podgen.runtime.editorial.attempts import attempt_identity


def pause_before_submit(run_id, stage):
    return pause_before_attempt_submit(attempt_identity(run_id, stage, 0, "role", None))


@contextmanager
def pause_before_attempt_submit(invocation_id):
    target = str(invocation_id)

    def stop(kind, identity):
        if kind == "model_submit" and identity == target:
            raise DispatchStopped(target)

    with bind(stop), pytest.raises(DispatchStopped) as stopped:
        yield
    assert stopped.value.args == (target,)
