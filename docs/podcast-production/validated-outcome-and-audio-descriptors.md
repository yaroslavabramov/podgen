# Validated reading outcomes and audio results

## Reading outcomes

The reading cycle checks the reader and fact reviews against the selected
script before publishing the last round and outcome in one transaction.
The outcome has a stable ID derived from the run. The API can read that
record and the run manifest without access to the private provider archive.

Audio preparation resolves each selected outcome once and requires a keep
decision. Each audio source stores the outcome, script and review references.
Publication checks access to those references in its own transaction.
For an explicit audit, `reading_outcome.audit_outcome` replays the archived
scripts, reviews, assignments and rewrites.

## Audio

The immutable journal is the source of audio history. `AudioJournal.attempt_keys` uses the existing consumer index on `source_ref` to address attempts. Processing revisions use the same index keyed by receipt. Bodies are loaded in batches of up to 64 references.

`execute_sample` returns a `SampleResult` with status, completed result reference, baseline and accounted cost. `process_result` returns the known decode and processing results. Rendering and accounting reuse these descriptors. Assembly gets exact references and checks their bindings against a fresh batch read. Status-only interfaces wrap the same operations.

An `OperationLedger` lasts for one locked operation. A normal transition updates the cost of the current take. After an exception, the affected entry is marked dirty and recovered from the durable journal before further work. If submit acknowledgement is lost, the attempt stays `outcome_unknown`. On receipt, the provider response is saved before local processing.

Unfinished local processing resumes with the same `processing_key`, including after restart between a processing record, a decoded result and final publication. Losing acknowledgement of a reprocess write does not create another paid attempt. Export and explicit audit can still read the full history. Baseline selection, PCM and master normalization remain separate from recovery.
