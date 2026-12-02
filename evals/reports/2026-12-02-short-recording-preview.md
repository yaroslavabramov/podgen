# Short recording preview

The previous audition executed planning, planning review/revision, recording,
editorial reading and factual reading before synthesis. The live user-triggered
attempt exhausted its elapsed budget before audio. No paid retry was started.

Version 2 supplies a product-authored 30–40 second fictional scene/plan to the same
native production recording operator. The prompts, model, reasoning parameters
and output limit are unchanged; a versioned immutable profile bounds the transport
deadline. Solo uses the normal draft stage. There is no planner or reading cycle,
external research or recognition. Native short-audio synthesis publishes a complete
preview WAV without declaring an accepted production episode. Old frozen previews
retain their original execution path.

Validation in the isolated qualified source tree, with reports absent: RU/EN ×
one/two host runs; exact production prompt and generation-setting comparisons;
completed-result replay; synthesis acknowledgement loss/recovery without repeating
writing or synthesis; concurrent admission and different-character identities.
The broader casting/context/catalog suite passed 22 tests before the two added
recovery/concurrency cases. Frontend: 17 tests and production build, including
retained unsaved settings/history after remount, history after saving, and blocking
paid preview admission if device storage fails.

Complete native fixture operation (real PostgreSQL, filesystem objects, offline
providers, three-second generated WAV): previous preparation 255 SQL, 15,779 bytes
read / 12,119 bytes published, 3.55 MB Python peak; new preparation 237 SQL,
14,939 / 11,279 bytes, 3.09 MB peak. Both issue zero generation requests. Identical
admission replay uses 2 SQL calls, no provider or object work.

Previous execution: 1,822 SQL, 15 count/generation/speech provider-fixture calls,
80 object reads / 2,421,092 bytes, 46 publishes / 1,830,010 bytes, 82.11 MB peak.
New execution: 528 SQL, 7 fixture calls (3 exact counts, 3 host generations, 1
speech request), 25 reads / 1,152,551 bytes, 22 publishes / 1,140,204 bytes,
7.39 MB peak. Completed replay uses 2 SQL, zero provider or object work. Raw traces
and measurements stay in tmp/show-casting/short-preview-*. No live generation
latency or forty-second audio peak-memory measurement is claimed from this fixture.

One draft per workspace/operator is retained on the current device, with a Home
resume link and an explicit storage-failure state. Cross-device draft recovery is
not implemented. Model adherence to the short target and conversational quality
have not been reevaluated with paid providers; no paid preview was triggered for
these checks. Long-history scaling remains covered by the separate context-history
measurement; this change does not add history scans to generation.
