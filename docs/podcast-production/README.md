# Podcast production architecture

Podgen turns a topic into a researched, scripted and narrated podcast. The episode coordinator runs hosted research, acquires the cited sources, commissions a plan and its review, and sends the accepted plan to the writer. An editorial reader and a fact-checker assess the resulting script independently. An accepted reading outcome can proceed to synthesis and assembly. The exported master still requires listening.

For a hosted installation start with the [browser API](hosted-api.md),
[deployment and recovery](hosted-deployment.md)
and [worker lifecycle](web-interface.md#worker-lifecycle).

## Code ownership

| Responsibility | Implementation |
| --- | --- |
| Screen state, playback, pending review answers | [Frontend](../../frontend/src). Server commands persist decisions. |
| HTTP routing, worker availability and command admission | [Web](../../backend/src/podgen/web). Episode commands check access and revision in the enqueue transaction. |
| Episode progress, child identity and restart | [Episode coordinator](../../backend/src/podgen/episodes/production). The CLI and HTTP worker use the same stages. |
| Acquiring evidence and resolving follow-ups | [Sources](../../backend/src/podgen/sources), [research](../../backend/src/podgen/research) and [retrieval](../../backend/src/podgen/retrieval). Index reuse does not grant document access. |
| Prompt composition and model requests | [Writing](../../backend/src/podgen/writing) defines role inputs. [Requests](../../backend/src/podgen/runtime/requests) compiles prompts and tool declarations without a database. [Provider adapters](../../backend/src/podgen/runtime/models) translate requests. [Invocation](../../backend/src/podgen/runtime/editorial/invocation) manages calls, recovery and tool turns. |
| Run admission, stage order, retries and delivery | [Production runtime](../../backend/src/podgen/runtime/editorial). [Offline evaluation](../../backend/src/podgen/runtime/evaluation) uses the same code for previews, exports and experiments. API and worker entry points cannot import it. |
| Contracts, authorization and durable records | [Domain](../../backend/src/podgen/domain) defines types and invariants. [Persistence](../../backend/src/podgen/persistence) owns the database, blobs and access checks. |
| Speech, rendering and review | [Audio](../../backend/src/podgen/audio) owns signal and speech transformations. [Audio execution](../../backend/src/podgen/runtime/recording) tracks submissions, results and repairs. |

[Project access](../../backend/src/podgen/persistence/project_access.py) owns the roles used by both SQL and Python. Check project membership on the caller’s transaction. Use the evaluation check for private writing and episode operations. A previously authorized read cannot grant access after a network wait.

The [writing service](../../backend/src/podgen/runtime/editorial/service.py) holds the run lock. Admission resolves the saved command and returns completed work before enabling any outbound action. Material loading is shared only during this synchronous check. Replays can read inputs and verify plan acceptance without instantiating a provider. The operation guard checks access again at execution boundaries. An uncertain submission retains its receipt and cannot silently become a new paid attempt.

[Dependency checks](../../backend/tests/test_architecture.py) reject cycles between modules and between sibling packages at every depth. They include imports inside functions, conditions and type checks. Domain code has no internal dependencies outside its package. Storage and audio depend only on the domain. The runtime assembles the inputs and passes them to the writing and research code. Tests share helpers without importing collected test modules. The checks inspect Python import statements and cannot resolve names constructed at runtime.

## Read the implementation

| Question | Guide |
| --- | --- |
| How do I prepare, start, inspect or resume an episode? | [Episode CLI](episode-production.md) |
| What source text actually reached a model? | [Acquisition](source-acquisition-runtime.md), [corpus](research-corpus-runtime.md), [source search](source-search.md), [role tools](research-materials-runtime.md) |
| What do the planner, writer and reviewers see? | [Role inputs](08-editorial-inputs.md), [writing profiles](writing-behavior-profiles.md), [planning](planning-v9.md) |
| How does a revision become the final script? | [Editorial recheck](revision-recheck.md), [reading audit](reading-audit-contract.md), [handoff to audio](validated-outcome-and-audio-descriptors.md) |
| How are calls, costs and uncertain outcomes recorded? | [Execution journal](execution-journal.md), [private journal](private-execution-journal-v3.md), [budget recovery](input-budget-recovery.md) |
| What is persisted once, and what is checked again? | [Whole-operation persistence](full-operation-persistence.md), [document publication](document-publication.md), [blob publication](blob-publication.md), [index reuse](reusable-source-index.md) |
| How are saved operations recovered? | [Technical recovery](technical-recovery.md), [planning continuation](planning-continuation.md), [editorial continuation](editorial-continuation.md) |

## Read the design

The numbered documents describe the target product and its acceptance criteria. They include capabilities beyond the current CLI, such as user-facing release approval, independently qualified audio packages and experimentally validated long-form writing strategies.

1. [System contract](00-system-contract.md) defines ownership, identity, workflow and publication.
2. [Sources and evidence](01-sources-and-evidence.md) distinguishes a saved document from a judgment about what it establishes.
3. [Research and editorial direction](02-research-and-editor.md) specifies the working question and its handoff to the writer.
4. [Story and writing](03-story-and-writing.md) covers structure, continuity and revision. [Editorial practice](03-editorial-practice.md) shows how this changes the words a listener hears. A two-host episode is recorded as a conversation between two agents: [recorded conversation](dialogue-recording.md).
5. [Verification and evaluation](04-verification-and-evaluation.md) covers claims, independent readings and comparative evaluation.
6. [Audio production](05-audio-production.md) defines performance, rendering, editing and listening.
7. [Platform and runtime](06-platform-and-runtime.md) covers execution, persistence and recovery.
8. [Implementation plan](07-implementation-plan.md) orders the work and defines the experiments and end-to-end acceptance cases.

The [design review](REVIEW.md) records decisions shared by several modules. The [evaluation record](../../evals/reports/README.md) explains what has been measured. A successful provider call, a reviewer’s approval and publication of a finished episode are three distinct events.
