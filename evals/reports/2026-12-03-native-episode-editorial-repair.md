# Native episode editorial repair

A newly prepared episode binds `episode-editorial/1` and its initial USD ceiling. After two ordinary revisions, the writing run can perform one further targeted revision if both final reports leave only addressed local work. The same reader and fact-check roles verify the result against the exact saved script. The normal path includes regressions introduced by an edit. A broad finding, an author's material request during the final repair, or continued disagreement leaves the episode stopped. Previously prepared episodes retain their archived admission behavior.

## Complete-operation measurements

Measured complete `EpisodeProduction.run` calls against local PostgreSQL and a filesystem object store with fixture providers, one source document and a one-turn script. Physical model counts and submissions are listed separately. Object writes count bytes staged, including attempts to publish a blob already present. The first row is the two-pass comparison point with a broad finding that stops the episode. It does not include speech output.

| Path | SQL statements | Bytes read | Bytes staged | Counts | Model submits | Research submits | Speech submits |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Two ordinary revisions, broader work remains | 4,913 | 3,355,311 | 2,010,340 | 18 | 18 | 1 | 0 |
| Native repair succeeds and assembles audio | 6,245 | 5,814,819 | 3,736,667 | 21 | 21 | 1 | 1 |
| Replay assembled episode | 4 | 0 | 0 | 0 | 0 | 0 | 0 |
| Budget validation stops before third author submit | 4,678 | 2,926,808 | 2,100,995 | 19 | 18 | 1 | 0 |
| Explicit USD increase resumes the stopped turn and assembles | 3,795 | 4,221,334 | 1,696,569 | 2 | 3 | 0 | 1 |

The resumed author request reused its saved exact count. The two new counts were for the independent rereads. Previously completed writing still incurs journal inspection on this resume.

Six new PostgreSQL tests passed, covering the retained earlier evidence against «впервые», both independent rereads, broader work, author request, reader refusal, exact count reuse, and cumulative USD inheritance through two explicit increases. The instrumented test process reached 1,118,719,904 bytes maximum resident set size across all six scenarios. No per-scenario memory peak was isolated. Document and history growth, real provider latency, and real cache charges remain unmeasured by these fixtures.
