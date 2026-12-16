"""Classify generic aliases only on first private ownership of content."""

from podgen.persistence.classification import _mark
from podgen.persistence.privacy_graph import protected_alias_origins
from podgen.persistence.read_authorization import AccessChange, notify

# `fresh` is the set difference of new and previously registered digests.
# A reused digest never triggers a walk, even with a different media type.
ALIASES = """
SELECT f.sha256 FROM fresh f
WHERE EXISTS(SELECT 1 FROM runtime_blob_refs r
             WHERE r.project_id=:p AND r.sha256=f.sha256 OFFSET 0)
   OR EXISTS(SELECT 1 FROM artifact_blobs a JOIN blobs b USING(project_id,storage_key)
             WHERE b.project_id=:p AND b.sha256=f.sha256 OFFSET 0)
   OR EXISTS(SELECT 1 FROM catalog_publications pub WHERE pub.project_id=:p
             AND pub.config->'published_assets' @> jsonb_build_array(
                jsonb_build_object('blob_ref',jsonb_build_object('sha256',f.sha256))) OFFSET 0)
"""


def protect_private_owned(tx, project, entry_id, aliases):
    if not aliases:
        return
    origins = protected_alias_origins(tx, project, dict.fromkeys(aliases, entry_id))
    if _mark(tx, project, origins, execution=True):
        notify(tx, AccessChange())
