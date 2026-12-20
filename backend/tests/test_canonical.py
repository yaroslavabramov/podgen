from pathlib import Path
from uuid import UUID

from podgen.domain.canonical import content_hash
from podgen.domain.contracts.common import ArtifactRef

ROOT = Path(__file__).resolve().parents[2]


def test_inputs_are_sets_but_payload_order_is_preserved():
    one = ArtifactRef(kind="Policy", artifact_id=UUID(int=1), revision_id=UUID(int=2))
    two = ArtifactRef(kind="Policy", artifact_id=UUID(int=3), revision_id=UUID(int=4))
    assert content_hash("Policy", "1.0", {"ordered": ["a", "b"]}, [one, two, one], []) == content_hash(
        "Policy", "1.0", {"ordered": ["a", "b"]}, [two, one], []
    )
    assert content_hash("Policy", "1.0", {"ordered": ["a", "b"]}, [one], []) != content_hash(
        "Policy", "1.0", {"ordered": ["b", "a"]}, [one], []
    )
    assert content_hash("Policy", "1.0", {"x": None}, [], []) != content_hash("Policy", "1.0", {}, [], [])
