# Blob publication

`Repository.save_blob` owns authorization and database publication. The object store owns immutable bytes and storage integrity. `blob_staging` owns one temporary file for the operation; it reads the caller's stream once, in 1 MiB blocks, and verifies any supplied SHA256/length before network I/O. Temporary files are removed on normal completion and exceptions.

The repository checks membership before accepting bytes, then checks current membership, evaluator classification and revocation after staging. It looks up `(project, SHA256, media type)` before uploading. After storage work it checks authorization again before publishing or returning the handle. No S3 call runs inside a database transaction. Full reads verify the original SHA256. Audio ranges verify the aligned blocks described below.

New keys contain project, complete content SHA256 and complete media-type SHA256. Existing database references, including historical random S3 keys and filesystem paths, remain unchanged. Content identity never confers access. A different project or media type has its own key and database row.

## Integrity and concurrency

For new S3 objects, `PutObject` sends an explicit SHA256 checksum and `IfNoneMatch='*'`. Large objects use sequential multipart upload with bounded seekable file ranges. Each part has a server-validated SHA256. Completion is conditional and its composite SHA256 must match the locally computed checksum of part digests. The multipart metadata records actual part boundaries; the complete input SHA256 is checked while calculating them. ETags are only opaque part handles.

A preexisting object is checked with `HeadObject(ChecksumMode='ENABLED')`: length, media type and the server's checksum must match the incoming staged content. A known checksum mismatch is an error, never a reason to overwrite. Multipart checksums are compared using the stored part boundaries. Historical objects without usable server SHA256 require one bounded streaming GET; user metadata or an ETag alone cannot establish integrity. This fallback never uploads a replacement.

Two concurrent writers may both transfer bytes, particularly multipart parts, but conditional completion permits only one finalized object/version. The losing upload is aborted and the winner is verified. A 409 without an available winner is an explicit failure; a later operation retries the same content key. Lost responses and failed DB publication likewise reuse that key instead of creating a new random object. Filesystem publication uses an atomic hard link, checks stored bytes in bounded chunks, and fsyncs the parent chain including the store root.

## Failure boundaries

A successful object write followed by failed or denied database publication can leave **one unregistered content-addressed object**. A retry verifies and reuses it. It is deliberately not deleted on failure: another publisher may already reference the same object. Rolling deployment alongside an old random-key writer can also leave that one unused deterministic object when the legacy writer wins the DB constraint. The maintenance job can retire an abandoned deterministic version after the recovery window.

Owned multipart uploads are aborted on ordinary errors, including losing a conditional race. Process death, a lost create-upload response, or a failed abort can leave incomplete parts. Deployments need an S3 `AbortIncompleteMultipartUpload` lifecycle rule. A process killed during local staging can leave `.upload-*` files; cleanup of abandoned staging and unregistered objects still requires reconciliation with a safety window. The existing platform lifecycle contract remains in effect.

The S3-compatible endpoint must support conditional PUT/complete, SHA256 part/object receipts and checksum-enabled HEAD. New writes fail closed if it omits required integrity receipts; there is no silent weakening for an incompatible endpoint. The tested SDK floor is boto3/botocore 1.43.124. HEAD requires permissions sufficient to distinguish a missing key and retrieve stored checksums (including applicable KMS permissions).

## Hosted storage and playback

Set `objects` in the API, worker and operator configurations to the same private,
versioned S3 bucket. A filesystem path remains valid for a local installation.
For example, a managed bucket can use the following object setting.

```json
{
  "objects": {"bucket": "example-private-podcasts", "region": "us-east-1"}
}
```

For a compatible service add an HTTPS `endpoint_url`. Plain HTTP is limited to
loopback tests. The SDK resolves credentials for each process. Keep them out of
configuration files and browser responses. Give the API read and checksum access
only. Workers and publishing operators also need conditional uploads and multipart
completion and abort. Reserve version restoration and deletion for operators.

The API accepts an episode revision, completed audition or approved catalog
identity. It resolves the exact linked recording on the server. Permission to
read one recording never grants storage access to its other inputs. Each response
can reuse immutable runtime links. Session, membership, publication, revision
and source withdrawals are checked again after storage reads before releasing
audio. An interruption or a failed check closes the object stream. Clients can
resume with a new authorized range request and the original strong ETag.

Staging computes SHA256 for each aligned 256 KiB audio block. The original blob
registration statement also stores the ordered digest bytes in
`media_block_hashes`. A 16 MiB file adds 2 KiB of hashes. One contiguous range
uses a single aligned GET. Verification consumes at most 4 MiB at a time and
trims the edges. A HEAD request transfers no audio. The first GET for a legacy
recording verifies its original length and SHA256 in a streaming pass before
persisting missing hashes. There is no upload or key migration.

The first waveform request streams and verifies the complete recording before
saving its 256 peaks. A PostgreSQL session lock per recording and derivative
coordinates concurrent cold waveform or legacy hash builders across hosts.
Up to two builders per API process may hold such connections. No SQL transaction
or grant spans the remote read. A saved waveform requires only a storage
availability check for the audio. Script timing comes from its own authorized
timeline.

## Version retirement

The [scheduled sweep](hosted-deployment.md#scheduled-storage-cleanup) scans
current keys one S3 page at a time. It checks old content-addressed keys against
both `blobs` and `execution_objects` in batches. Unknown projects, legacy paths,
multiple versions, delete markers and missing or inconsistent upload metadata
are outside its scope. It never downloads the body.

For each candidate the operator takes the same project write lock as the
publishers, rereads both catalogs under READ COMMITTED and records the exact
version in `retired_object_versions`. Only after commit does it request deletion
of that version. A publisher that registered first keeps its object. A publisher
that verified the retired version before losing the lock rolls back its whole
registration, including any private receipt. Concurrent repeatable-read writers
retry SQL on serialization failure. A retry of the sweep can finish a failed or
uncertain delete. Reuploading the same bytes creates an independent version.
Keep retirement records with the project, including through restore. The table
grows by one row per retired version.

## Retention and restore

- **Worker scratch.** Give each worker private temporary space. A job keeps
  at most 128 anonymous Unicode projections and 256 MiB in total. One larger
  document can occupy the cache alone, up to four times its original byte
  length. Job exit, cancellation and handoff to a later poll close the files.
  Size the volume for all concurrent jobs, their largest individual documents,
  upload staging and codec scratch. A standalone text reader owns its projection
  until that reader is released.
- **Failed writes.** Set the incomplete multipart expiry later than the longest
  allowed active upload. After a crash, clean named staging files only after
  the owning process has stopped. Quarantine unregistered keys for longer than
  the upload and retry window. Use version retirement for eligible S3 objects. For manual cleanup,
  exclude active writers and reconcile historical keys and retained backups.
  Avoid a bucket-wide expiry rule on completed objects.
- **Shared and archived data.** Keep published objects and their versions while
  any live, archived or recoverable record refers to them. Archiving an episode
  changes its visibility in the library. Withdrawal blocks use immediately and
  remains part of the authorization history. Shared samples retain their native
  receipts even after catalog withdrawal.
- **Backups.** Protect database backups and object versions together. Record the
  database restore point and corresponding bucket versions. Retain those versions
  through the last backup that needs them. Set the retention period and deletion
  process for the deployment before accepting customer data.
- **Restore.** Keep dispatch and public access closed. Restore PostgreSQL and
  object versions to the same point, then apply later withdrawals, suspensions
  and catalog revocations and invalidate old sessions. Verify stored lengths
  and SHA256 against the restored bindings. Exercise a range, a waveform and a
  denied read under separate principals. Reconcile later receipts, outstanding
  holds and uncertain paid calls before enabling workers.

## Evidence

The [private media checks](../../evals/reports/operations.md#private-media-and-worker-storage)
cover complete HTTP reads, local and remote range costs, recovery and withdrawal.

A historical comparison recorded 4 MiB and 64 MiB uploads against the original implementation at `31b545cb`. On the 64 MiB case, first publication went from 64 MiB uploaded and 128 MiB downloaded to 64 MiB uploaded and zero downloaded. A duplicate issued one HEAD, transferred no object body and reused one stored object. Integrated SQL-double counts were eight statements on first save and seven on duplicate. A loopback HTTP service separately checked native SDK checksums and multipart ordering. These results describe the measured doubles and loopback transport. Production PostgreSQL and an external S3 service were outside that trial.

Protocol references: [S3 conditional writes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html), [server-validated checksums](https://docs.aws.amazon.com/AmazonS3/latest/userguide/checking-object-integrity-upload.html), [multipart checksum tutorial](https://docs.aws.amazon.com/AmazonS3/latest/userguide/tutorial-s3-mpu-additional-checksums.html), [current multipart limits](https://docs.aws.amazon.com/AmazonS3/latest/userguide/qfacts.html). Reviewed 2026-11-13.
