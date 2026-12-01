# Current execution state

The private journal owns both immutable facts and disposable current-state projections.
One checkpoint transaction publishes its fact, attempt state and physical-step state.
Readers obtain descriptors directly; they never replay payload history to answer a
current-state question. Archive and explicit audit readers retain the complete facts.

Invariants: projections reproduce revision-ordered folding, including terminal
semantic completion and physical failure propagation. Legacy descriptors seed the
projection when their first private fact arrives. Migration rebuilds from retained
facts without changing requests, receipts or accounting. Rollback exposes neither
facts nor their projected state; replayed commits do not apply a change twice.

Projections confer no access. Every read authorizes the run, the distinct input
sets and all contributing entries, including historical withdrawals and revoked
owned bytes. Authorization is local to the metadata transaction and never spans
provider or remote object I/O. Projection storage grows with attempts and physical
steps, rather than observations. Historical access checks remain indexed SQL work;
they must be measured rather than described as constant-time. Distinct input
bindings are projected by attempt/step/input identity. Live withdrawal queries
join the revocation indexes to retained facts; ordinary authorization does not
load and deduplicate the entire fact history.

Qualification requires a complete offline episode before/after comparison, query
and storage attribution, exact native requests and outputs, completed resume,
rollback/concurrent checkpoint tests and growth/withdrawal cases. Any unqualified
phase remains explicitly open in the evaluation report.
