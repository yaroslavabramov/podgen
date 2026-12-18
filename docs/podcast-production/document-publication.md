# Document publication

Acquisition owns durable request, received-original and extracted-output receipts.
A receipt commits with its verified blob binding. Storage and extraction run outside
SQL transactions; each publication checks current membership.
The final document publishes one metadata-complete SourceRevision, its extraction
configuration, SourceRepresentation and document outcome atomically. Failed
extraction publishes the received source without a representation.

The common artifact publisher accepts a bounded graph of named artifact/runtime
nodes and prepared bytes. Singleton creation and package import use this same
implementation. It reads all operation identities before substituting local refs,
then validates fingerprints and the union of external inputs. New nodes resolve
from the complete in-memory graph. Tables, links and events use multirow inserts;
returned rows form envelopes without post-insert reads. Only SQL is retried.

Acquisition journal version 2 has a closed reference policy. Unknown reference
paths fail validation; callers cannot supply permission flags. Output refs use
ordinary record authorization.

A lost commit acknowledgement is resolved by immutable operation/receipt identity.
An existing storage binding under a different key must be verified outside SQL
before it can enter a receipt. Serialization retries reuse prepared bytes and do
not repeat fetch/extraction. Completed outcomes are never inferred from memory.


PublicationScope owns only the exact root/savepoint identity and active read
views. Replacing the root transaction fails, including immediately before the
archive callback returns. Savepoint changes and SQL mutations clear the cached
roles and metadata of active reads. Multirow statements and identity reads
are chunked at 64 within the same atomic transaction; this does not impose a new
64-node limit on existing packages.

AcquisitionStore.start owns one initialization transaction: exact request/result
and recovery-state lookup, optional request registration, and the authorized
configuration read. Only immutable values leave it. The selected configuration
remains bound to the request; authorization decisions do not survive network or
storage waits. Subsequent blob receipts recheck effective rights before commit.
