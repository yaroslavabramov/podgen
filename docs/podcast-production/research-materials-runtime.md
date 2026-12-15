# Saved hosted research → writing

`research-materials-prepare` admits an already completed hosted research run and explicitly selected saved acquisition results. It does not perform research, fetch URLs, construct knowledge cards, call a model, or derive the writing assignment. Supply an existing `Assignment` explicitly; the full hosted commission remains backend provenance.

The admission retains the complete report, original reported occurrences, exact source revisions/representations, acquisition receipts, blobs and hashes. A deterministic, gapless H1/H2 partition supplies M sections. S numbers follow the report's final Markdown Sources list, independently of acquisition order; native annotation offsets remain unvalidated provenance. A section's citation links are reported associations, never verified source support.

Readable original acquisitions take precedence; otherwise the first readable retained fallback in acquisition order is selected with its explicit role. Catalogs distinguish available, partial, unavailable and not acquired. Explicit source assessments can restrict acquired material, never create readable evidence. Unavailable overrides remove the readable document. Catalog titles come from a leading retained Markdown heading, available source metadata, or the reported label; the title basis and heading range are retained.

## Model views and tools

The initial planning request contains the writing assignment, `research_contents` and `source_catalog`. Planning, independent plan review and plan revision use the ordinary production workflow, models and round limits. They can open report sections with `read_material` and underlying retained documents with the existing `search_sources`/`read_source` tools.

`read_material` takes `{material_id, start, end, context}`. Offsets count section-local Unicode characters; `end=null` reads the next page. Continue at `next_start`; neighboring M identifiers provide navigation. Optional before/after context has separate actual report ranges and shares the character budget. R receipts record report reading and never enter the E source evidence catalog.

The writer receives the **complete selected sections**, the accepted plan and compact catalogs. Source documents are opened separately; a cited 200k-character source is not automatically attached to the writer. Fact review receives report navigation and honest source bibliography, with no report passages represented as original evidence. Its actual E reads survive required revisions as P passages and subsequent audit memory. The cold reader receives its existing script-only view.

`research_material_contract` pins admission digest/reference, sectioning, projection, instruction-adapter and evidence-description versions. `frozen-corpus-tools/5` adds report reading and planning tool access. Existing inputs keep their previous tool definitions, instructions and frozen manifests. Admission and reading reauthorize the repository dependency closure; stale in-memory text cannot bypass revoked access.

### Research tool instructions

New runs pin `tool_instructions=research-tool-instructions/2` inside `frozen-corpus-tools/8`.
Version 1 keeps its original guidance to ask conceptual questions in the episode language.
[The catalog](../../backend/src/podgen/writing/research_materials/tool_catalog.py) renders each declaration
from the execution argument model once per variant. Search capabilities, document scope, grouping,
pagination and repeated results have independent wording. Only a field without an owner in the argument
model can receive scope-specific guidance. The contract stores a complete fact-review search declaration
and an anchored research request. Both the initial request and later turns select whole declarations.
A forced checkpoint exposes only the state saver.

For a concept, choose a question in the likely source language. Cross-language retrieval remains
available. Exact names, numbers and wording can be searched directly. During initial planning,
the model can request research as soon as the report raises a question that affects story selection.
Local searches and independent research requests can share a turn. During revision the planner
checks retained documents first and requests research in a later turn if a significant gap remains.
The [planning instructions](03-story-and-writing.md#plan-a-complete-account) govern this choice.
An S scope selects one document. An M scope selects documents cited by a report section.
Source-only review omits M and report tools. Multiple windows containing the same text do not
establish independent support. Search previews identify where to read. Only reading an original
issues E evidence. The recording hosts receive no tools, so the storyteller keeps the selected text
without a catalog action. The cold reader has no research access.

Unmarked durable manifests use the archived declarations in `writing/prompts/history/runtime/research-tools.json`.
Their original per-role hints and payloads are preserved. Change the instruction version with any future
wire change and run [the final request checks](../../backend/tests/test_research_tool_instructions.py)
against both transports, source-only mode and saved requests.

## Commands

Use the ordinary `podgen.writing_cli` with project, actor, object store and `PODGEN_DATABASE_URL` configured. In Bash, define `pgn=(python -m podgen.writing_cli --project PROJECT_UUID --actor ACTOR_UUID --objects OBJECTS_DIRECTORY)`. `prepare.json` follows `PrepareResearchMaterials` in `podgen.research.materials.contracts`: operation ID, hosted run ID, saved selection IDs, explicit assignment and optional access assessments.

```sh
"${pgn[@]}" research-materials-prepare \
  --input prepare.json --out shared-ref.json
"${pgn[@]}" preview \
  --shared-ref @shared-ref.json --case CASE --stage plan \
  --profile @profile-planner.json --run-id RUN_UUID --out plan-preview.json
"${pgn[@]}" run \
  --run-id RUN_UUID --case CASE --author-ref @shared-ref.json \
  --writer-profile @profile-author.json --reviewer-profile @profile-editor.json \
  --planner-profile @profile-planner.json --plan-reviewer-profile @profile-editor.json \
  --export-dir export
```

Evaluator export writes the complete admitted report, readable source texts, admission, source/catalog ranges, original preparation and retained result/acquisition provenance under `research/`; fixed-plan clearances retain their original journal provenance.

Prepare and preview are offline. `run` and `resume` execute model calls. The defaults retain one allowed plan revision and two allowed script revisions. Review the full actual request and instruction changes before a paid run; inspect the resulting plan and its separate review before evaluating downstream quality.

## Fact-only native search and narrow research (`frozen-corpus-tools/8`)

New runs use `/8`; saved `/7` and older manifests retain their original model-facing requests and research commissions. New manifests pin `role_tool_scope=planning-report-selection/1`. Only planning and plan review receive `select_research_result` and its instructions. Earlier unscoped manifests retain their original tool lists. Factual review receives anchored `request_research`; OpenAI factual review also receives Responses `web_search` with low search context. Existing model profiles are reused. Hosted search requests enforce its 128,000-token window in checkpoint planning and dispatch.

New factual commissions record two settings in the manifest. With
`shown-source-passages/1`, the initial request lists the original questions of
available supplemental reports. Repeated library hits point to their previous
delivery in the same assessment and distinguish identical text from a different
excerpt at the same location. The journal retains the full acquisition receipt
when the model receives an unavailable-source result.

With `measured-fact-window/1`, a normal turn must fit its actual tool window
with one full answer reserved. The subsequent state-saving turn uses the
model's local-tool window and needs room for the working answer and its own
answer. At 128,000 and 200,000 tokens respectively, with a 24,576-token answer,
the working input limit is 103,424. The provider counts the actual requests.
If a new tool result makes even the state-saving request too large, its omitted
exchange is stored before dispatch and remains readable after a checkpoint or
an authorized retry. Saved runs without these settings retain their original
requests and window policy.

Hosted search supports navigation. Obtain a chosen document with `request_source`, then read its retained text with `read_source` to create E receipts. The journal records hosted tool usage separately in `web-search.json` and `run.json.web_search`. Unknown network outcomes remain uncertain. Existing count, token, cache and refusal accounting remains authoritative.

New runs pin `responses-web-search-receipt/3`. A completed action with an ID and no action details counts once toward `tool_calls` and `unknown_action_calls`. Only explicit searches count toward `search_calls`. Keep the original response intact and omit opaque items from subsequent model input. Duplicate IDs and malformed actions still fail validation.

Ordinary resume can reconcile an archived `/2` rejection if the terminal answer completed and only the missing action details prevented recording it. Verify the original partial receipt, append only the missing calls and restore the active tool step in one checkpoint bound to its completed provider receipt. Final output validation still runs. An existing receipt supplies no source evidence by itself.

For both direct and structured factual requests, `targeted-script-context/1` validates exact anchors against the immutable caller script hash and attaches complete original turns and adjacent turns. Its exact script reference stays in the private caller context. The dedicated English research commission receives verified text; `output_language` controls generated prose.

`targeted-research-handoff/2` resumes the same assessment through the existing hosted-research lifecycle. Its bounded JSON answer is validated against retained document bytes and source paths. `targeted-research-answer/1` returns only the short answer, limitations, exact S excerpt ranges and relevance. These locations still require `read_source`; they are not E receipts. Only necessary excerpt documents are acquired, reusing the ordinary acquisition/admission mechanism.

Malformed/oversized answers, fabricated quotes and missing documents yield explicit unresolved/unavailable results without publishing a completed X answer or repeating paid research. Saved native results and acquisitions survive interruption; concurrent resolution uses the existing run lock and explicit busy rejection. The [targeted result parser](../../backend/src/podgen/research/materials/targeted_parser.py) checks the response before publication.

Hosted research stores zero-byte HTTP responses as `hosted-research-http/2` with
a null blob binding. The immutable receipt retains the status, headers and
transport error. Its archive exports a zero-byte response file. Nonempty bodies
and saved `hosted-research-http/1` records use the existing authorized blob path.
A failed poll preserves the known provider job for the next resume.

An isolated PostgreSQL replay used a protected empty hash, one or nine prior
exchanges and a simulated zero-byte poll timeout. Each attempt made one provider
GET and read the 429-byte saved request. Before the fix, generation and evaluation
used 31 and 44 SQL statements respectively and failed before committing the
receipt. After the fix, they used 46 and 54, committed the receipt and wrote no
object. Counts were constant across both histories. The replay used a local file
store and a provider double.

Newly prepared `/8` runs also pin `source_tool_contract.search_argument_policy=recoverable-search-result-version/1`. Only factual model tool execution converts `source_search_result_version_mismatch` for a supplied continuation key into an explicit tool error. The response returns no old results and supplies retry arguments for the intended query/scope with `result_version=null`, `offset=0`, and no alias continuation. Authorization is checked again before returning it. Other conflicts, storage failures and access failures propagate. Saved manifests without this pin preserve the previous stopping behavior.

## Shared bound research orders

New writing manifests pin `research_request_contract=bound-research-orders/1`. Direct factual tools, structured requests and terminal episode `needs_material` use one binding to the immutable originating script and neighbors. The original material scope owns the reusable research order; a writing run owns its local interpretation and S/X names. Reordered/duplicate anchors and changed caller rationale do not create another paid order. Each call retains complete original arguments and a reference to its local shared result, with fresh authorization before reuse.

Terminal questions remain separate. Progress preserves processed questions and the remaining unresolved question; incomplete research prevents continuation. Restart reuses the prepared/completed child and saved interpretation. Local parser upgrades are append-only and do not resubmit paid work. Saved manifests without the pin keep their prior behavior. Complete research remains synthesis, not an editorial keep or an E source-reading receipt.

## Local unavailable-source recovery

Material results, including `unavailable`, admit their server-produced references
before publication through the existing input and private checkpoint authorization.
An unavailable document is an acquisition result; recovery does not reclassify it
from HTTP status or fetch it again.

`writing recover-source-result --run-id RUN --stage fact-review --invocation-id INVOCATION --call-id CALL --export-dir DIR`
is an explicit local action. It only reconciles a current unfinished `request_source`
whose exact paid response and immutable material operation result are retained after
`unbound_private_checkpoint_source`. Run/stage/attempt/call, full original arguments,
operation identity and current permissions are checked. Successful, pending,
unrelated and uncertain provider outcomes are not eligible.

One atomic checkpoint publishes the tool result and a versioned
`local-source-result-recovery/1` next-request candidate built by the normal turn
assembler. The action stops before input counting or generation, creates no new
physical turn and returns `stop_reason=before_external_count`. Saved requests and
paid receipts remain unchanged. The run projection becomes `prepared`; this is not
an editorial decision or permission to dispatch.

A repeat reads the exact existing checkpoint and reauthorizes its admitted closure
without reopening original request/response or acquisition bodies. Export is a
separate optional local read of the prepared application/native wire requests.
Ordinary `run`/`resume` still authorizes any subsequent external action separately.

## Format-independent targeted report delivery

New `frozen-corpus-tools/8` manifests pin
`targeted_report_delivery=retained-report-navigation/2`. The ordinary stage entry
passes the already loaded manifest to `WritingEvaluation.material_resolver`;
material restoration alone does not reread the manifest. Saved manifests without
this key retain their original resolution and model-facing behavior.

When a completed fact review requests more material, the episode resolves each
question under that same writing manifest. Under /2, a validated passage or a
reported source URL gives the reviewer an original to examine. The rule applies
equally to structured responses and prose. With neither, the terminal question
stays open and the report stays available. A link alone never supports a factual
verdict. Saved /1 runs keep the earlier terminal decision. The model sees the
same report-reading controls in both versions.

A completed targeted report is admitted byte-for-byte as X context regardless of
its text format. Delivery includes the original question, an exact bounded report
window and selectable citation leads. `read_research_result` still pages the full
report with R receipts. New admissions also expose the current page's citation
leads, and `list_research_sources` pages the complete bibliography. Reading a
report or listing its links never acquires that bibliography. Source identities
require an exact reported/resolved URL association within the active materials;
a redirect token or matching domain alone does not establish one.

Strict structured answers retain their useful path: only their explicit evidence
URLs are resolved, literal quotations are checked against retained originals, and
matching S/start/end locations are returned. Rejected quotations remain separate.
Neither the report nor a located quotation is an E receipt; the reviewer must
call `read_source` on the original. Unstructured, malformed and incomplete answers
remain readable X context without becoming verified assertions.

`research.materials.report_delivery.recover_saved(resolver, run_id, key, guard)`
explicitly upgrades a saved targeted result locally. The resolver must opt into
the new delivery contract; `key` is its existing `material-research-order:…` or
`material-request:…` key. The operation reads the original completed child's
handoff directly and appends a versioned delivery plus admission. It does not call
commission, prepare or hosted research, and does not change historical requests,
reviews, original result or paid report. Provenance and result share one atomic
record; a replay or concurrent recovery reuses it. The new X admission is available
to subsequent unsent stages through ordinary material restoration. Technical
order identities stay in archived results rather than the model-facing message.

### Addressed paid-turn restoration

A cold factual-review resume restores compact authorized history metadata and the
latest completed physical turn after the active checkpoint boundary. Its immutable
request is authoritative, including shortened checkpoint input. Completed calls
in that response retain their operation identities and E numbers; pending and
remaining calls continue through the normal resolver. The following request uses
the same context/window selection as continuous execution. Failed, unsent and
uncertain turns retain their existing explicit retry/reconciliation rules.

Private history is projected in pages of 64 immutable entries with fresh run,
input and entry privacy checks. Legacy events use the authorized batch reader.
Only control fields, receipt IDs and search delivery identities enter the index;
native requests and tool bodies remain behind their ordinary read boundary.
Authorized retry lineage reuses that same index for receipt numbering; its exact
failed-request and permission checks remain mandatory. No new manifest or
model-facing contract is introduced.

The active writing instruction surface is `writing/prompts/current/`, including
research reading, operational and runtime continuation messages. A new research
manifest pins exactly the initial fact review's source-off instruction variant
with its original complete instruction fingerprint. Subsequent current edits do
not affect report-off preparation or resume. Hosted web search and its include
remain available in the comparison. New scoped source-off runs retain source
search/history navigation without exposing the X report catalog; older scoped
choices and saved requests keep their archived behavior.

## Batched tool calls: batched-tool-calls/1

New durable research contracts pin `tool_call_batching=batched-tool-calls/1`. Their requests set `parallel_tool_calls=true` (OpenAI) or `disable_parallel_tool_use=false` (Anthropic), so independent searches and reads can share one physical turn instead of resending the whole conversation once per call. The gateway executes the returned calls in order with the existing per-call intents, results and receipts. `save_working_state` may stand alone or close a batch as its last call; any other placement, or two state saves, is rejected as before. Saved contracts without the pin keep one call per turn and their original instruction bodies. The current durable tool instruction says the same.

A state save the tool refuses (empty notes or resume state, or a receipt the role never obtained) is returned to the model as a tool error, and the next request asks for the save again with the refusal in view. After two refused saves in a row a third stops the role with `research_context_checkpoint_invalid`, as a single refusal did before. The count is read from the journal, so replaying the role neither repeats a paid turn nor grants further attempts. A repeated save request is never deferred: if it does not fit the window the role stops with `research_context_checkpoint_unavailable`. PostgreSQL-free: `backend/tests/test_research_window.py`.

Offline: `backend/tests/test_tool_call_batching.py`; PostgreSQL: the production run in `backend/tests/test_run_cost_budget_runtime.py` asserts the flag on every tool request.

## Line research for research requests

New episodes keep Gemini Deep Research for the initial dossier. CLI and web workers require `EXA_API_KEY` alongside the existing provider credentials. The episode journal pins `source_loader: exa-contents/1` at preparation. A row without that pin retains native acquisition for the initial dossier.

New writing manifests pin `supplemental_research: line-research/5`. An open research question goes to [Exa Agent](https://exa.ai/docs/reference/agent-api/create-a-run) with low effort. The hosted job lock protects submission, polling and publication. The submitted query includes the question, its reason, output language and episode context. A completed answer is bound to the original query and effort before opening the writing run's materials. An invalid response stops publication and leaves its receipt available for diagnosis. Reports use the shared `line-synthesis/1` format. Only the original document can supply source passages. Script-bound checks still use Terra and require matching quotations.

Both the initial dossier and new open follow-ups use [Contents](https://exa.ai/docs/reference/get-contents) for missing documents. Under the job lock, the [loader](../../backend/src/podgen/research/exa/contents.py) resolves Google citation redirects, groups duplicate destinations and saves the ordered selection before the first paid request. Each batch of up to ten URLs gets an immutable intent and a raw receipt. Resume replays a recorded response. A missing receipt after dispatch, missing or blocked text, or a failed batch falls back to ordinary acquisition. No second paid POST is made for that batch. Each run keeps its own source names. Extracted text has unknown coverage. The research export includes `contents/costs.json`, the selection and response bytes. The open follow-up total includes its Contents charges only when all receipts are priced. Main dossier extraction charges are separate from Gemini's invoice.

The [collector](../../backend/src/podgen/research/line/findings.py) keeps each distinct summary with its URL. It reuses this run's page IDs, groups missing links by transport URL and admits them through the existing batch reader before indexing. Unavailable pages retain their URL and an explicit availability flag. The report can still be read. A completed job with only leads returns `unresolved` and a readable report. An empty or invalid answer returns `unresolved` with a reason and no X identifier. The paid response stays in the child journal. Resuming a failed import reuses the saved answer. The [delivery tests](../../backend/tests/test_line_synthesis.py) cover these cases, concurrent resume, archive export and local search.

### Earlier commissions and shared behavior

Version 4 uses Terra for open questions with the same linked report format. Saved commissions keep their original request and provider.

Runs pinned with `supplemental_research: line-research/1` send open (untargeted) requests to the line researcher and keep script-bound fact questions on the hosted path; the paragraph below describes that researcher. An untargeted `request_research` from the planner, plan editor or fact check then commissions a line researcher instead of a hosted Deep Research job: `gpt-6.1-terra` with web search and a `read_url` tool. Every page it opens is acquired through the run's normal `request_source` path and becomes an S source of that writing run. Each finding must quote text the reader returned; code verifies the quotation against the admitted source text and rejects the rest. Passes continue with the earlier findings as already known until a pass adds fewer than `min_new_findings` or the line budget (`max_usd`, pinned rates) is reached. Every turn is journalled before submission and its response before use; a submission with an unknown outcome is never resent. The result is admitted as an X report whose source map points at the admitted S sources. Runs pinned before this version keep the hosted path. The planner requests line research when the material it has read cannot fill an act's time with distinct developments.

Batch reading applies to versions 3 through 5. One model turn can read several windows of the same page or independent URLs. Under the writing run lock the reader checks the packet and previously admitted sources once and groups transport-equivalent URLs. It uses the same three-worker scheduler and shared browser/extraction slot as initial corpus acquisition. Each worker saves its own outcome under the existing URL, profile and rights identity. The reader reauthorizes existing admissions after network waits and assigns new source numbers in call order. A failed batch drains active acquisitions and leaves the model response and completed downloads available for replay. Tool output is saved only after the full turn succeeds. A later turn may retry a temporary refusal. Versions 1 and 2 keep sequential reads. See `backend/tests/test_line_document_batch.py`.

Versions 2 through 5 share the same routing for script-bound questions. A fact question bound to script turns (`targeted-script-context/1`) is then also executed by the line researcher, with its own task (`BOUND_INSTRUCTIONS`: settle the claim as worded in the anchored turns) and a single pass capped at `max_usd=0.75`. Ownership and lifetimes:

- The bound order stays one shared commission per question, script and configuration. Its ledger scope records the executor that actually runs it (the researcher's instructions and profile), so an order created under `line-research/1` or without a researcher is a different, hosted order and resumes unchanged.
- Pages the researcher opens are sources of the run that executes the turn. The report of a bound order cites pages by URL, never by a run's S names, and is delivered through the retained-report delivery: the run that read a page sees its own S name next to the excerpt; another run asking the same question receives the same report without a model call or a fetch and admits a page only when it asks for it.
- A journaled read keeps the name the reading run gave the page. When another run resumes the same unfinished order, each replayed read is bound to that run's source for the same URL, admitting the page there if needed; a quote is always verified in the resuming run's own text.

Offline: none. PostgreSQL: `backend/tests/test_line_research.py` (shared order, executor in the ledger, delivery to a second run, resume by another run) and `backend/tests/test_episode_material_continuation.py` (planner and fact questions inside one episode). Not exercised against the live provider yet.
