# Gemini dialogue delivery comparison

Resumed the four samples authorized in chat `6b0ebac9-26a0-83e9-a092-d7fdf62be020`. Exact archived requests were used without changes. Source: first four turns of `tmp/dialogue-long/clock.turns.jsonl` (Atlantic cable dialogue).

Artifacts, provider responses, receipts, usage, hashes and processing scripts: `tmp/voice-energy-2026-12-01/`. Original WAV files remain in each variant directory; top-level MP3 files are loudness-normalized listening copies.

| Variant | Voices / direction | Seconds | Listening loudness, LUFS |
| --- | --- | ---: | ---: |
| 01-baseline | concierge + podcaster, no style | 68.85 | -16.39 |
| 02-engaged | same voices; conversational, lively, warm curiosity | 66.59 | -16.23 |
| 03-energetic | same voices; animated, enthusiastic, playful curiosity | 68.74 | -16.18 |
| 04-alternative | Puck + Laomedeia, no style | 64.26 | -16.10 |

All four submissions returned complete HTTP 200 responses. Each original is mono 24 kHz 16-bit WAV. All four listening MP3 files decode successfully. Two-pass loudnorm targets -16 LUFS, -1.5 dBTP; dynamic normalization was required for all variants. Reported output loudness refers to the normalization filter before MP3 encoding.

Prior baseline failure was DNS before submission (HTTP 0, zero response bytes); its state and empty response were archived separately. No completed or uncertain paid work was retried. Four successful submissions used 1,200 input tokens and 6,713 audio tokens; 17,223,896 response bytes; operations took 23.073 / 16.588 / 16.862 / 21.084 seconds; peak process RSS 65,552,384 bytes. Cost estimate from saved rates: $0.061017, not billing confirmation.

No winner selected: subjective delivery, exact spoken fidelity and speaker consistency still require listening. No independent ASR was run. Product defaults and production code were unchanged. No heavy test suite was needed for this sample-only operation.
