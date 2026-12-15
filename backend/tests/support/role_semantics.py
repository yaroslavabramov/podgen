"""Shared role semantics test inputs and helpers."""

from uuid import uuid4

from podgen.domain.contracts.common import RuntimeRef
from podgen.runtime.evaluation.editorial_inputs import EditorialMaterials
from podgen.writing.editorial_contract import EditorialInput
from tests import FIXTURES

GPS_CASE = FIXTURES / "role-projection/gps"


def archived_materials():
    packet = EditorialInput.model_validate_json((GPS_CASE / "research-input.json").read_bytes())
    return EditorialMaterials(packet, RuntimeRef(record_kind="user_input", record_id=uuid4()), ())
