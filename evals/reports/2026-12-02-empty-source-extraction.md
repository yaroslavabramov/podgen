# Empty source extraction recovery

The prepared episode stopped in materials after successful hosted research. The WordReference original returned HTTP 418 with a 115-byte HTML body. The local extractor produced zero characters. Publishing its text checkpoint hit the existing protected SHA for empty bytes and raised `reference_unavailable`.

The acquisition stage now rejects empty or whitespace-only extractor output before publishing text. It uses the existing durable extraction-failure outcome: preserve original bytes and source metadata, publish no text representation, allow configured fallbacks, then return unavailable if none succeeds. Corpus ownership, operation identities, access checks, retry semantics and production prompts are unchanged. Actual inaccessible content still fails authorization.

## Verification

- Existing acquisition and corpus suites plus initial regressions: 25 passed.
- Final four regressions: protected empty SHA, empty HTML/whitespace, browser fallback, replay without repeated fetches, and a two-document corpus completing with one unavailable and one readable document.
- Ruff passed.
- Reproduced the failing document from its saved original, with HTTP/provider requests prohibited. The fix published its source failure outcome; it did not restart the episode, hosted research, browser fallback or paid generation.
- The corrected acquisition module is loaded in the local application after restart; unrelated recording changes remain excluded from its qualified source tree.

## Measurements

Measured the same saved original through acquisition initialization and the original-document stage, including SQL, local extraction and publication. Each measurement used a fresh process. Full exports and measurement code are in `tmp/empty-source-fix/`.

| Operation | SQL | HTTP/provider calls | Original bytes | Time | Traced peak memory | Result |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Baseline | 21 | 0 | 115 | 0.470s | 9,235,634B | Access denied during empty text receipt; transaction rolled back |
| Fixed | 33 | 0 | 115 | 0.434s | 8,647,072B | Original source failure published; zero text representations |
| Fixed replay | 14 | 0 | 115 metadata only | 0.070s | 724,351B | Saved outcome reused; no extraction or original-byte read |

The successful path executes more SQL than the aborted baseline because it publishes source metadata and the failure outcome. The source operation retains bounded reads and existing corpus concurrency; no history scans or caches were added. These figures cover the failing document stage, not all 108 report URLs or the complete episode. Disk traffic was not instrumented. The full episode remains stopped pending an explicit request to resume paid generation.
