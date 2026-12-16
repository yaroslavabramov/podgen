"""Project/content/media identity, server-checked writes and bounded legacy verification."""

import hashlib
from contextlib import contextmanager

from botocore.exceptions import BotoCoreError, ClientError

from podgen.domain.errors import ContractError

from .blob_staging import BLOCK_SIZE, StagedObjectStore, verify
from .s3_integrity import checksums, full_checksum
from .s3_publication import create, error_code, missing


class S3ObjectStore(StagedObjectStore):
    def __init__(self, client, bucket: str):
        self.client, self.bucket = client, bucket

    def close(self):
        self.client.close()

    def _address(self, project_id, ref):
        if not ref.storage_key.startswith(f"{project_id}/"):
            raise ContractError("invalid_blob_scope")
        return dict(Bucket=self.bucket, Key=ref.storage_key)

    def _head(self, project_id, ref):
        try:
            return self.client.head_object(**self._address(project_id, ref), ChecksumMode="ENABLED")
        except ClientError as exc:
            if missing(exc):
                return None
            raise

    def check_available(self, project_id, ref):
        try:
            head = self._head(project_id, ref)
        except (ClientError, BotoCoreError) as error:
            raise ContractError("media_storage_unavailable") from error
        if not head or head["ContentLength"] != ref.byte_length or head.get("ContentType") != ref.media_type:
            raise ContractError("blob_integrity_error")
        checksum = head.get("ChecksumSHA256")
        if checksum and head.get("ChecksumType") != "COMPOSITE" and "-" not in checksum:
            if checksum != full_checksum(ref):
                raise ContractError("blob_integrity_error")

    @contextmanager
    def open_range(self, project_id, ref, start, stop):
        complete = start == 0 and stop == ref.byte_length
        if not complete and not 0 <= start < stop <= ref.byte_length:
            raise ContractError("invalid_media_range")
        address = self._address(project_id, ref)
        if not complete:
            address["Range"] = f"bytes={start}-{stop - 1}"
        try:
            result = self.client.get_object(**address)
            try:
                if (
                    result["ContentLength"] != stop - start
                    or result.get("ContentType") != ref.media_type
                    or "Range" in address
                    and result.get("ContentRange") != f"bytes {start}-{stop - 1}/{ref.byte_length}"
                ):
                    raise ContractError("blob_integrity_error")
                yield result["Body"]
            finally:
                result["Body"].close()
        except ClientError as error:
            code = "blob_integrity_error" if missing(error) else "media_storage_unavailable"
            raise ContractError(code) from error
        except BotoCoreError as error:
            raise ContractError("media_storage_unavailable") from error

    def publish(self, project_id, staged):
        return self.publish_version(project_id, staged)[0]

    def publish_version(self, project_id, staged):
        ref = staged.reference(project_id)
        head = self._head(project_id, ref)
        if head is not None:
            self._verify_head(project_id, ref, staged, head)
            return ref, head.get("VersionId")
        try:
            return ref, create(self, staged, ref)
        except ClientError as exc:
            if error_code(exc) not in ("PreconditionFailed", "412", "ConditionalRequestConflict", "409"):
                raise
            # A concurrent winner must be independently checked; never overwrite or choose a new key.
            head = self._head(project_id, ref)
            if head is None:
                raise
            self._verify_head(project_id, ref, staged, head)
            return ref, head.get("VersionId")

    def verify_existing(self, project_id, ref, staged):
        staged.matches(ref)
        head = self._head(project_id, ref)
        if head is None:
            raise ContractError("blob_integrity_error")
        self._verify_head(project_id, ref, staged, head)

    def _verify_head(self, project_id, ref, staged, head):
        if head["ContentLength"] != ref.byte_length or head.get("ContentType") != ref.media_type:
            raise ContractError("blob_integrity_error")
        checksum = head.get("ChecksumSHA256")
        if checksum is not None and head.get("ChecksumType") != "COMPOSITE" and "-" not in checksum:
            expected = full_checksum(staged)
        elif checksum is not None and "podgen-part-size" in head.get("Metadata", {}):
            try:
                size = int(head["Metadata"]["podgen-part-size"])
            except ValueError as exc:
                raise ContractError("blob_integrity_error") from exc
            _, expected = checksums(staged, size)
        else:
            # Historical objects may have only user metadata or an unrelated checksum algorithm.
            # Neither metadata nor ETag establishes SHA256 integrity.
            for _ in self.iter_read(project_id, ref):
                pass
            return
        if checksum != expected:
            raise ContractError("blob_integrity_error")

    def read(self, project_id, ref):
        with self.open_range(project_id, ref, 0, ref.byte_length) as body:
            data = body.read()
        verify(data, ref)
        return data

    def iter_read(self, project_id, ref, *, block_size=BLOCK_SIZE):
        checksum, size = hashlib.sha256(), 0
        with self.open_range(project_id, ref, 0, ref.byte_length) as body:
            while chunk := body.read(block_size):
                checksum.update(chunk)
                size += len(chunk)
                yield chunk
        if size != ref.byte_length or checksum.hexdigest() != ref.sha256:
            raise ContractError("blob_integrity_error")
