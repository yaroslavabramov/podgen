# Recover unavailable original bodies, not only extracted text

The episode stopped again at document 101/108, before saving its received-original receipt. The TIME archive URL returned HTTP 406 with zero bytes. The empty SHA was already private in the project. Previous fixes handled only extraction output; they did not cover original-body publication. This is why the same authorization exception resurfaced at an earlier stage. Compared the penicillin and light-speed episodes: both use the exact same acquisition settings as this episode. Their retained corpora have 63 and 49 original responses respectively; none is empty or HTTP 406. They completed with available/unavailable source outcomes (56/7 and 48/1). This establishes a previously unexercised response case in these two successful runs; it does not identify a recent configuration change or establish that every earlier episode was free of this defect. The comparison export is `tmp/empty-source-fix/successful_comparison.txt`.

## Complete receipt boundary

Renamed `text_publication` to `receipt_publication` and applied its existing transactional public-byte check to every acquisition byte receipt, including received originals. The existing staged publication and project lock still own byte identity and fresh authorization. Only the explicit `RestrictedSourceBytes` result is translated into a durable unavailable-document outcome. No original/body/SHA reference is exposed for rejected received bytes. Extracted output keeps its existing failure outcome with its accessible original. Both proceed through the existing fallback owner. Generic authorization errors, lost membership, revoked bytes, and inaccessible retained records remain fatal.

No provider/model configuration, archived successful receipt or completed research is changed. Saved source outcomes remain immutable and are reused. The fix removes the prior extraction-only opt-in instead of adding a separate original-body storage path. There is no cache or history walk.

## Validation

- 73 acquisition, corpus, reference-policy, materials and resolver tests passed.
- A separate new complete preparation regression passed: native acquisition of an empty protected original, nonempty protected original, empty extracted HTML, protected extracted shell, and readable source; corpus publication; frozen material publication; generation-side material loading; exact replay without repeated fetches. Four sources are unavailable, one is readable, and the full report remains available to the writer. Total tested scope: 74 distinct tests.
- Four original-body regressions cover empty HTTP 406 and nonempty protected bodies, each with and without browser fallback. Public exposure remains denied, receipts/outcomes have no rejected body references, and completed operations do not fetch again.
- Existing private-text tests retain fatal membership-loss/revocation behavior. Ruff and diff checks pass.
- Native HTTP inspection reproduced the actual TIME response (HTTP 406, zero bytes, protected SHA). Original diagnostics are under `tmp/empty-source-fix/`. No hosted research, text generation, speech generation or paid production resume was issued.

## Whole-operation measurements

`tmp/empty-source-fix/measure_received_body.py` measures complete native acquisition in an isolated test project, excluding setup. Fetches use synthetic HTTP responses: protected empty original followed by readable browser fallback. Object totals instrument FileObjectStore reads/publications, excluding temporary staging files. Each first call runs in a fresh process; replay runs in that process.

| Operation | SQL | Fetch responses | Model/provider calls | Bytes read | Bytes published | Time | Traced peak |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline, fails on original receipt | 21 | 1 | 0 | 0 | 0 | 0.064s | 1,354,342B |
| Fixed, fallback and terminal result published | 77 | 2 | 0 | 3,030 | 3,030 | 0.163s | 1,437,132B |
| Fixed replay | 13 | 0 | 0 | 0 | 0 | 0.026s | 135,501B |

The successful operation does more work than the aborted baseline: failed-source outcome, fallback acquisition/extraction, full representation and terminal receipt. The policy check is bounded per new byte receipt, independent of history/document count, within existing corpus concurrency. No repeat work is added to terminal replay.

## Limits

102 of this episode's 108 source operations are complete. The remaining real acquisitions, full real material preparation and downstream writing/audio have not been resumed. Integration coverage is not a claim that this episode has finished. The live server is updated with the corrected acquisition modules while unrelated recording work remains excluded from its qualified source tree.
