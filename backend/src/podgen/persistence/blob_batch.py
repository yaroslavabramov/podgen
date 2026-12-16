"""Stage a bounded group of complete byte values for the common blob publisher."""

import io
from contextlib import ExitStack

from podgen.domain.errors import ContractError

from .blob_publication import publish_staged


def save_blobs(repo, project, values, *, publish=None):
    if not values or len(values) > 64:
        raise ContractError("invalid_blob_publication_size")
    # The bytes already belong to the caller. The shared publisher checks
    # membership and every digest together before the first storage request.
    with ExitStack() as stack:
        staged = [
            stack.enter_context(repo.objects.stage(project, io.BytesIO(data), media))
            for data, media in values
        ]
        return publish_staged(repo, project, staged, publish=publish)
