# Independent show language and host count

Language (Russian / English) and one / two hosts replace the internal production
profile selector. Names, custom manner and relationship text survive switches;
locale-specific voices change to compatible defaults. A temporarily removed second
host is restored within the editor session. Interface suggestions are English.

Installation variants explicitly pin speech and recognition language. Original
preset IDs, fingerprints and Russian transport versions are preserved. Source
language comes from the frozen writing manifest without additional fragment reads.
English verification uses its own routing and number equivalence; Russian morphology
is excluded. Existing native owners retain receipts, budget, retries and publication.

## Verification

Qualified source tree excludes concurrently edited recording/opening work and has
no `evals/reports/` directory. The broad backend suite passed 95 tests (adapters,
fidelity, local replacement, production and language integration). Frontend: 14 tests
and production build passed. Native English integration covers show persistence,
episode configuration pinning, writing and speech; provider transports are offline.
A separate English verification test covers report validation, saved-receipt
reprocessing and no second recognition request.

Browser: switched language and host count, preserved names and custom descriptions,
and played the prepared English Kore sample immediately (9.89 seconds, EN preset
URL, no generation dialog). Original user draft and Russian voices restored.

## Complete-operation measurements

Real PostgreSQL and filesystem objects, native short audition with offline provider
fixtures; tracemalloc adds substantial runtime overhead. Baseline Russian prepare:
255 SQL calls, 7 object reads / 15,779 bytes, 3 publishes / 12,119 bytes, 3.55 MB
Python peak. English: 255 SQL, 7 reads / 15,681 bytes, 3 publishes / 12,021 bytes,
3.38 MB peak. Neither preparation dispatches generation.

Baseline execution: 1,822 SQL calls, 15 offline provider count/generation/speech
calls, 80 object reads / 2,421,092 bytes, 46 publishes / 1,830,010 bytes, 82.11 MB
Python peak. English: same call counts, 2,420,284 bytes read, 1,829,280 bytes
published, 82.06 MB peak. No added fragment queries or provider work. The operation
still has the existing large native query count; this change does not optimize it.
The baseline's completed retry used 2 SQL calls, zero object/provider work.

Real sample playback baseline RU: 3 SQL, 1,435,782 response bytes, 3.37 MB peak;
EN: 3 SQL, 1,424,262 bytes, 3.35 MB peak. A 100-byte EN range uses 3 SQL and
0.24 MB peak. Both playback paths issue zero provider calls. Catalog provisioning
reused all 32 Russian samples and published 30 English samples. Three saved successful
receipts needed local linear loudness reprocessing; no repeated speech submission.
Raw provisioning receipts and measurements stay in `tmp/show-casting/`.

No paid full English episode or paid English conversation was generated. Long-history
scaling, English narration quality and English repair audio quality have not been
measured with live providers. English routing conservatively requests review for
small literal differences rather than assuming Russian phonetic equivalence.
