# Running an episode from a topic

The [episode CLI](../../backend/src/podgen/episode_cli.py) manages a solo episode from initial research to a WAV master. It requires an initialized PostgreSQL repository, the actor and project that own the episode, the object store for that project and a settings file referencing existing authorized profile revisions. The chosen voice must support the requested language. Setup and dependencies are in the [backend guide](../../backend/README.md).

From the repository root, activate the backend environment and export `PODGEN_DATABASE_URL`. Keep provider credentials in the environment or use the CLI’s global `--env-file` option. Set `PROJECT_ID`, `ACTOR_ID`, `OBJECT_STORE`, `SETTINGS_FILE` and `EPISODE_RUN_ID` to the project UUID, actor UUID, object-store directory, settings file and a new episode UUID. The [settings model](../../backend/src/podgen/episodes/production/contracts.py) defines the required fields. For example, after provisioning those inputs:

```sh
python -m podgen.episode_cli \
  --project "$PROJECT_ID" --actor "$ACTOR_ID" --objects "$OBJECT_STORE" \
  --run-id "$EPISODE_RUN_ID" prepare \
  --topic 'How engineers laid the Atlantic telegraph cable' \
  --output-language ru --min-seconds 1800 --target-seconds 1800 --max-seconds 1980 \
  --settings "$SETTINGS_FILE"
```

`prepare` is provider-free. It validates and saves the exact configuration, including the language, voice and duration. To execute that saved run, use the same global arguments followed by `run --export-dir tmp/episode-export`. This step can incur research, writing and synthesis charges. Alternatively, `start` takes the same topic and settings as `prepare`, requires `--export-dir` and performs both operations. A reference-state file may supply the project, actor, database and object-store settings through `--reference-state`. It belongs to the installation that created it.

| Command | Effect |
| --- | --- |
| `status` | Return the current phase, review count and reason for any stop in a bounded read. |
| `pause` | Persist a stop before the next external action. The current response can still be recorded. |
| `run` | Continue saved work, respecting a pause. |
| `resume` | Clear a pause and continue saved work. Uncertain paid submissions require reconciliation. |
| `export --export-dir DIRECTORY` | Export retained research and writing artifacts, and the master if it has been assembled. |

Research is polled every 15 seconds by default. `--step` returns control when the coordinator must wait for another poll. Reuse the episode UUID to inspect or resume that episode. A different topic or configuration requires a new UUID.

### Solo voice timing

For a new solo episode, the preset measurement takes priority. Without one,
production checks the [studio readings](../../backend/src/podgen/audio/duration_reference.py)
for an exact match on provider, model, voice, language, audio settings and
direction. The two Russian readings use Gemini `gemini-3.8-flash-tts` with
natural delivery and a 48 kHz master.

| Voice | Script words | Master frames | Target words for 30 minutes |
| --- | ---: | ---: | ---: |
| `ru-ru-concierge-1` | 1,653 | 35,122,560 | 4,066 |
| `Puck` | 2,610 | 51,718,560 | 4,360 |

Preparation freezes the selected measurement for the run. Resuming an older
run preserves its original timing, including the absence of a measurement.
Unmeasured Russian solo scripts retain the 110 words per minute fallback.
Dialogue uses the hosts' rate. Actual recording length can vary.

When a solo word estimate exists, the writer sees a suggested share of the
target for each act based on its time range. Only the total minimum matters
for recording. The coordinator counts spoken words after each draft or edit.
Below the minimum it commissions a whole-script revision alongside required
editorial repairs, within the two ordinary passes. Missing evidence still
takes priority. The final local pass cannot expand the script.

If both readings clear a script that remains short, the episode stops before
synthesis with `episode_short_script_confirmation_required`. Read the saved
script and inspect `shortfall` and `revision` in `status`. To authorize paid
recording of that version, use `resume --accept-short-script REVISION`.
Plain `run` and `resume` cannot release it. This decision cannot waive
unresolved factual or editorial findings.

### Initial research instructions

Web and CLI preparation use the same [brief selector](../../backend/src/podgen/episodes/production/dossier.py). Omit `research_instructions` in new settings to use the bundled brief. Earlier installations copied a stock text into the settings. Only its exact fingerprint after the provider's trailing-whitespace normalization selects the bundled brief for new episodes. A custom instruction remains authoritative. Preset fingerprints and saved show revisions stay intact.

The parent pins `initial_research_brief` at insertion. A missing pin on a historical row means the original configured text. An interrupted preparation uses the saved selection even when the research child was never created. Keep published brief versions immutable. The hosted manifest records the actual text, wire request and hash. Dispatch and resume use that manifest. The episode service derives the research job ID without reading the prompt again.

### Recoverable Terra readings

For installations whose data policy allows temporary provider storage, create a
Terra reviewer profile for new episodes:

```sh
python -m podgen.writing_cli \
  --project "$PROJECT_ID" --actor "$ACTOR_ID" --objects "$OBJECT_STORE" \
  profile-create --model gpt-6.1-terra --context-limit 200000 --output-limit 24576 \
  --reasoning-effort medium --verbosity high --roles editorial_reviewer \
  --allow-reader-background --out "$REVIEWER_PROFILE_REF"
```

Pass `--reviewer-profile "$REVIEWER_PROFILE_REF"` to `prepare` or `start`, or use
that reference in `reviewer_profile_ref` in the settings file. The first script
reading and its editorial rechecks save the response ID before polling. They use
`background=true` and `store=false` under `openai-reader-background/1`. OpenAI
keeps this data temporarily to enable retrieval, typically around ten minutes.
[OpenAI background mode](https://developers.openai.com/api/docs/guides/background)
[OpenAI data controls](https://developers.openai.com/api/docs/guides/your-data)

`resume` retrieves a known response without submitting again. If the provider
never acknowledged the request or the response expired before capture, the run
needs attention and keeps the original usage reservation. Saved run manifests
keep their original transport. The permission only applies to script readings
and rechecks, and fact and plan reviewers keep their existing request settings.

## Ownership and terminal states

The parent saves the configuration, phase and deterministic child identities before dispatch. Each child owns its request, response, charges and recovery history. A project-scoped lock and conditional state transitions prevent two executors from adopting conflicting work. Access is checked at external actions and public reads.

The [episode checkpoint](../../backend/src/podgen/episodes/production/progress.py) records the writing run ID, command and ordered history together. Initial writing, automatic repair and operator-authorized continuation use the same registration operation. A restart before child admission uses the saved command. Once the child has a journal, its manifest owns the request. An identical reservation can be replayed without adding a second run. A conflicting command cannot reuse the identity.

Supplemental research continues the same accepted plan. The ordinary process permits two completed script rewrites in total across material continuations. The settings pin the research-job allowance and the audio budget. A stop exposes the failed stage and reason. Replaying an uncertain paid operation as a new submission can bill it twice.

### Speech requests

New episodes save `provider-speech-parts/1` in their initial checkpoint.
The [partitioner](../../backend/src/podgen/episodes/production/speech_parts.py)
applies the operator's `audio_max_part_characters` ceiling and the selected
adapter's limits together. The ElevenLabs adapter accepts 2,000 characters.
Inworld accepts 2,000 UTF-16 units and 100 utterances. MiniMax counts inserted
newlines within its 9,999-character maximum. The Fish and Gemini adapters add
no local text ceiling. Older checkpoints retain their original partition policy.

Keep an utterance whole when it fits. Otherwise prefer sentence boundaries,
then word boundaries, then a character boundary. Offsets address the spoken
projection. Assembly checks the entire approved text in order and preserves
tempo. Under `ffmpeg-assembly-input/1`, local preprocessing retains decoded PCM
and loudness adjustment runs once on the assembled master. A local processing
revision can reuse a saved successful synthesis response. Earlier errors and
PCM remain in the archive.

New episodes pin `speech-pauses/1` in the initial checkpoint. During assembly,
the [join policy](../../backend/src/podgen/audio/assembly/pauses.py) measures
quiet audio at both ends of each join in 10 ms windows below −46 dBFS.
It fills only the shortfall to 500 ms between paragraphs, 380 ms between
sentences within a turn, or 220 ms on a speaker change. A split within a
sentence adds no pause. Longer natural pauses and all original samples remain
intact. Short ramps inside the added padding soften nonzero endpoints.

The assembly manifest records the target for each join. The result records
the measured quiet spans and inserted frames under `pcm_assembly.joins`.
The playback frame map excludes padding from each source span. Recognition
uses the new master, and retakes recalculate spacing from the new recordings.
Existing checkpoints without a join policy keep their original timing.

`assembled` means the master exists and acoustic review is pending. `production_ready` remains false until the product’s release requirements have been satisfied.

## Assembled audio verification

New episodes (`prepare`/`start`) receive `audio_verification` by default: Fish `transcribe-1-pro` at $0.006 per minute (checked 2026-11-12) and `max_repair_rounds=2`. `FISH_API_KEY` is checked with the other credentials before the first paid call. Saved configurations without the setting render as before (`audio-render/1`).

The `audio-render/2` manifest pins the synthesis and verification budgets. Each synthesis reserves its cost against the remaining amount. The editorial repair loop stops at `max_repair_rounds`. The first assembled master is transcribed once (`audio-verification/1:0`). An `automatic_repair` finding (the recording added or lost at least three words) re-synthesises the parts that contain the finding’s spoken words according to `frame_map`; the review clip margin never widens the selection. The new master is assembled from the new takes. Only re-synthesised parts are transcribed (`audio-verification/1:<round>:part:<n>`). The new master’s recognition is composed without a request (`audio-fidelity-derived-processing/1`, `audio-derived-recognition/1`): unchanged parts keep their earlier words, shifted to their new position, and re-synthesised parts contribute their own recognition; `sources` records both. Findings, the review page and finding-based replacements use this composed recognition, so unchanged audio gains no new recogniser noise. A rerun finds completed re-synthesis by its reason and pays nothing again. Inserted text that survives the last round stops the stage with `episode_audio_repair_exhausted`. The result is `progress.audio_verification` (`episode-audio-verification/3`).

New verification runs share one `audio_verification.max_cost_usd` ceiling for the initial master, retake recognition and authorized delivery retries. Each submission reserves its exact PCM duration at the pinned price, rounded up to a billionth of a dollar. Every submission intent counts, including rejections and unknown outcomes. Composed recognition uses saved words without reserving more. The worker reads the ceiling directly from the render manifest for every delivery.

A complete provider rejection of recognition (for example HTTP 402, insufficient API credit) stops the stage. `retry-recognition --reason TEXT` authorizes one more delivery of the rejected recognition within the remaining budget, using the same audio.

## User review, replacements and acceptance

After `assembled` the automatic work is finished; the user continues with commands:

- `review --export-dir DIR` writes `index.html` with the findings of the final recognition: a clip, the script text with the place marked, and what was recognised. Recogniser artefacts (same lemma, a name in Latin script) are folded separately.
- `repair --candidate-id ID [--candidate-id ID …] --export-dir DIR` is itself the user’s confirmation. Each finding gets a `/3` replacement selected by its words in the script, synthesised with neighbouring context and localised; all replacements go into one new master (`local_master`). `progress.audio_repairs` stores the replacement texts and the `target_check` of each inserted phrase; the full master is not transcribed again. A `repair` that cites findings of an earlier master is rejected because their recognition belongs to other audio.
- `accept --reason TEXT --export-dir DIR` accepts exactly the master the user heard: `episode-audio-acceptance/1` records the actor, master, audio sha256, reason and time, and the status becomes `accepted`. Accepting the same master again changes nothing; replacements are refused after acceptance. `DIR` receives `master.wav`, `script.txt` and `acceptance.json`.

For automation `accepted` is equivalent to `assembled`: `run`/`resume` start nothing. It is not yet a `ReleaseManifest`: show notes, their review, a separate transcript and AudioQA do not exist.
