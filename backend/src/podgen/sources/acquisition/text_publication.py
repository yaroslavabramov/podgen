"""Classify an unpublishable extraction without weakening repository access checks."""

from podgen.domain.errors import AccessDenied
from podgen.persistence.database import one


class RestrictedExtraction(ValueError):
    def __init__(self):
        super().__init__("source_extraction_private_bytes")


def require_public_text(repo, tx, project, blob):
    """Run inside the receipt's locked publication transaction, before its INSERT.

    Freshly derived text can equal private archive bytes. Do not publish that
    text or include it in the source outcome. Revocation and lost membership
    remain authorization failures, not unavailable-source results.
    """
    repo._acl(tx, project, write=True)
    flags = one(
        tx,
        """SELECT
        EXISTS(SELECT 1 FROM protected_byte_hashes WHERE project_id=:p AND sha256=:sha) AS protected,
        EXISTS(SELECT 1 FROM blob_access_revocations WHERE project_id=:p AND sha256=:sha) AS revoked""",
        p=project,
        sha=blob.sha256,
    )
    if flags["revoked"]:
        raise AccessDenied()
    if flags["protected"]:
        raise RestrictedExtraction()
