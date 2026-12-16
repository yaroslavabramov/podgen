"""Collect source references once. Check their exact bindings in each publication snapshot."""

from itertools import batched

from podgen.domain.contracts.common import ArtifactRef, RuntimeRef
from podgen.domain.errors import ContractError
from podgen.domain.references import walk_values
from podgen.persistence.database import query

PAGE = 128


def collect(command):
    owned = {obj.reference for obj in command.objects.values()}
    return {ref for view in command.views for _, _, ref in walk_values(view["payload"]) if ref not in owned}


def key(ref):
    if isinstance(ref, ArtifactRef):
        return "artifact", str(ref.revision_id)
    if isinstance(ref, RuntimeRef):
        return "runtime", str(ref.record_id)
    return "blob", ref.storage_key


_BOUND = """SELECT COALESCE(jsonb_agg(jsonb_build_array(resource_kind,identity,binding)), '[]'::jsonb)
    FROM execution_input_resources
    WHERE project_id=:p AND set_id=:binding_set AND identity=ANY(CAST(:binding_ids AS text[]))
    AND resource_kind IN ('artifact','runtime','blob')"""


def selection(refs, command, params):
    """Inline one bounded page. Large checkpoints validate external references in pages."""
    if not refs or len(refs) > PAGE:
        return "NULL"
    params.update(binding_set=command.input_set_id, binding_ids=list({key(ref)[1] for ref in refs}))
    return f"({_BOUND})"


def external(refs, command, parents):
    private = {
        view["record_id"]: view["record_kind"] for row in parents.values() for view in row["archive_views"]
    }
    private.update({view["record_id"]: view["record_kind"] for view in command.views})
    for ref in refs:
        if isinstance(ref, RuntimeRef) and str(ref.record_id) in private:
            if private[str(ref.record_id)] != ref.record_kind:
                raise ContractError("private_reference_kind_mismatch")
        else:
            yield ref


def validate(tx, project, command, refs, rows):
    for page in batched(refs, PAGE):
        source = rows
        if source is None:
            params = dict(p=project)
            sql = selection(page, command, params)
            source = query(tx, sql, **params).scalar_one()
        found = {(kind, identity): binding for kind, identity, binding in source}
        if any(found.get(key(ref)) != ref.model_dump(mode="json") for ref in page):
            raise ContractError("unbound_private_checkpoint_source")
