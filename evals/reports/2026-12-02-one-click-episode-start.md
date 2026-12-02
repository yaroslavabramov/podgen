# One-click launch and storyteller selection

The composer formerly saved preparation only; the live server also disabled paid
episode actions, hiding the second start button. Generate episode now admits a
durable production command in the same request, and the local server was explicitly
restarted with both paid actions and paid previews enabled at the user's request.
No existing prepared episode was automatically started.

Episode-specific storyteller selection copies the saved cast and changes only its
roles. The native compiler pins the resulting voices, identities and knowledge
boundaries. User-facing cards match the prototype's selected storyteller / reacting
host layout, support mouse and keyboard selection and keep full character text in
the data while limiting the visual summary to two lines.

Verification in the isolated qualified source tree (concurrent recording edits and
reports excluded): 18 backend interface/start tests, including real background
worker consumption through native research/writing/audio to assembled output using
offline provider fixtures. Duplicate HTTP requests after that work preserve provider
call counts. Concurrent initial submissions converge to one command; a fault between
preparation and queue admission is recoverable on retry (one additional targeted
test passed). Changed storyteller configuration for an existing run is rejected;
show settings remain unchanged. Frontend: 18 tests and production build. Browser:
role selection with mouse/arrow keys, unchanged names/voices, and Generate episode
enabled for a supplied question. No paid QA episode was submitted.

Complete admission operation measured against real PostgreSQL/filesystem objects
with the worker disabled: previous prepare + command uses 2 HTTP requests, 61 SQL,
641 response bytes, 635 object bytes read/published and 1.53 MB Python peak. One
launch request uses 64 SQL (including serialization/authorization), 572 response
bytes and 1.45 MB peak. It reads the same 635 object bytes; the already-present
immutable object is reused with no new publication in this warm run. Replay uses
18 SQL, zero object I/O and 0.11 MB peak. All admission paths make zero provider
calls. Raw measurements are in tmp/episode-start/. The downstream production path
is shared rather than reimplemented; live-provider latency and larger histories
were not benchmarked for this change.
