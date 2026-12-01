# Ready-made voice samples — 2026-12-02

Corrected the voice picker: Listen starts playback of a prepared shared sample.
There is no quote, generation mutation or payment confirmation in that flow.
The old voice-preparation HTTP endpoint was removed. Conversation auditions keep
their existing behavior. The user's unsaved form selections were preserved during
the live update and compared against the rendered controls afterward.

A small operator batch provisions native samples once. Immutable publications are
keyed by exact synthesis request and playback configuration, independent of actor,
show or preset names. Samples are authorized on each read and streamed with ranges.
Native journals continue to own intents, receipts, uncertain outcomes and audio
processing. Batch reservation is checked before dispatch; starts are spaced to
respect the installed provider's request limit. No automatic paid retry was added.

Qualification: 16 backend casting/catalog tests, 13 frontend tests and the
production build passed; the four catalog tests were rerun after publication
binding checks. Backend qualification used the isolated source tree with reports
absent. Tests cover request identity reuse across presets, concurrent preparation,
budget refusal, unknown outcomes, removal of browser generation, ranged reads and
revocation. Browser playback of Podcaster 1 started immediately (`paused=false`,
9.97s duration, no media error) without an additional dialog.

Measured full public playback: 3 SQL calls, 1,435,782 delivered bytes, 0 provider
calls, 0.0353s, 3.21 MiB peak Python allocation including TestClient collection.
A 100-byte seek: 3 SQL calls, 100 delivered bytes, 0 provider calls, 0.0082s,
0.23 MiB peak. Public playback reads no synthesis journals and performs no writes.
The prior flow admitted a personal job and requested paid generation on Listen.

The initial live batch exposed complete HTTP 429 refusals. Explicit one-time
operator recovery used linked native attempts for those confirmed refusals only,
with pauses; successful audio was not synthesized again. Two peak-headroom failures
were locally reprocessed from successful saved provider receipts at lower linear
playback targets. Raw receipts and operator runs remain under ignored tmp storage.
Audio generation succeeded on the real provider; voice quality has not been
individually auditioned across the full catalog. No production prompts changed.
