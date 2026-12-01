# Why an episode repeatedly checks its inputs

## One episode on the current working tree

A fresh PostgreSQL database ran the normal episode fixture through acquisition, planning, revision, readings, audio assembly, completed resume and export. The fixture used one fetched document and provider doubles. A SQL observer recorded the actual project, actor, purpose, set IDs, read/action flags, calling stack and SQLAlchemy transaction object for each prepared-input authorization statement. It did not intercept decisions. The fixture passed. The source fingerprint covering backend Python, migrations and tests matched before and after. This run includes the in-progress working-tree changes and is separate from the pinned before/after comparison.

| Measured in this fixture | Observed |
| --- | ---: |
| SQL statements specifically checking prepared-input sets | 1,158 |
| Distinct input-set identities | 11 |
| Distinct requests including identity, actor, purpose and read/action mode | 24 |
| Separate transactions issuing these statements | 523 |
| Repeat of the exact same request in the same transaction | 0 |
| Audio transactions issuing these statements | 18 |
| Separate single-set checks per such audio transaction | 10 |

All 18 audio transactions checked the **same ten sets**, all in read mode. The trace shows this during loading of the accepted reading, recording audio preparation and provider results, and assembly. Across all phases 900 checks occurred inside the normal episode runner and 258 during export. The table counts one expensive family of SQL statements. Different transactions can see different permissions.

## How the multiplication happens

1. Each new stage can add references to the run's previous inputs. The binder extends the previous generation and stores the expanded requirements under a new identity. A later result retains provenance pointing to the entries and input generations that produced it.
2. Generic reads and writes traverse the result's references. Runtime metadata can already be fetched in batches, but `ScopeAccess.runtime` asks `authorize_sources` about each visited record. The SQL layer can combine sets it receives together. Sets encountered on successive records usually arrive separately. Memoization within one transaction distinguishes different generations even if most of their rows are identical.
3. At the next read, publication or external I/O boundary, a new transaction must observe current access. The live query checks membership, bindings, withdrawals and byte restrictions against the prepared resources again. The expansion's stored owner versions detect stale metadata. Matching versions alone do not prove current access.

The retained large episode's final database contains 12 input generations for its writing run. Their sizes range from 1,126 to 1,159 rows. **1,126 rows are identical in every generation**. Across the generations there are 13,826 stored requirement rows and 1,159 distinct ones when comparing purpose, kind, owner, identity, binding and both requirement flags. These rows include metadata as well as underlying assets. This is a different episode from the one-document working-tree fixture.

## Consequence for the whole operation

On the matched large historical replay with ready document projections, server statistics attribute 15.662 seconds to prepared-input authorization before the preceding work and 15.489 seconds after. Total top-level PostgreSQL execution after the change was 24.554 seconds. This one check family accounted for 63% of database execution time, across writing (1,771 calls), export (304) and audio (280). Of the 2,355 calls, 925 came through runtime result provenance. Journal checkpoint preflight and commit accounted for another 272 and 358 respectively. Preflight and commit can have an object upload between them. Removing either decision changes behavior under a concurrent withdrawal.

Other costs have different causes. With one versus 32 documents in the earlier current-release growth fixture, SQL increased by 4,369 statements. Of that increment, 3,134 were inside material preparation and 1,189 inside writing. The acquisition path fetches, persists and validates each source. The historical replay also showed a completed resume costing five client statements. Neither a full restart of completed work nor repeated paid generation explains the measured multiplicity.

The historical end-to-end phase times were 552.2 and 548.8 seconds respectively. Database execution time measures only work inside PostgreSQL. It excludes client, network and provider latency. These offline results give no production latency estimate.

## Implications for the design

The repeated cost comes from pairing a fine-grained journal with a growing, heavily overlapping authorization unit. Keep the journal states that make paid calls and recovery reliable. For each local operation, first collect the exact requirements of all participating records and check the union in one bounded read. Across operations, separate the immutable dependency description from the small set of facts that can change access. A fresh decision at publication, external dispatch or public read must cover current membership and all applicable withdrawals, privacy and catalog changes, including changes in other owning projects. Reusing only the existing project version as a permission token would miss changes.

A redesign should be judged by how many distinct requirements one audio handoff checks when editorial history grows, how the complete episode scales with documents, and whether a withdrawal between two steps takes effect. The traces establish repeated work. They do not establish how many checks can safely be eliminated or the eventual speedup.

Raw working-tree trace, observer, source fingerprint and test log are in `tmp/episode-access-diagnosis/`. Historical before/after server statistics and stacks are in `tmp/generation-operation-rework-2026-12-01/warm-{before,after}/replay-profile.json`. Input generation overlap was computed from the `execution_input_sets` and `execution_input_resources` tables in the latter run's `completed.dump`.
