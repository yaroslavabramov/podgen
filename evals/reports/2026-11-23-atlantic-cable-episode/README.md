# Laying the Atlantic telegraph cable: the first episode from topic to checked audio

**Outcome: a 28:33 (1,713.3 s) master was heard by the user and accepted.** The script passed two independent readings (`keep`). The audio passed recognition of the whole master, automatic re-synthesis of a part that contained foreign text, and two local replacements for findings the user confirmed by ear. This is an evaluation episode, not a `ReleaseManifest`: the code does not yet produce the specified set of show notes and their review, a separate transcript, AudioQA and acceptance records.

The listening files were kept outside the repository.

| File | Contents |
|---|---|
| `atlantic-cable.wav` | master, 48 kHz PCM, sha256 `7c70de2834bde6683b9e85cc8182858b41b2cc0726e9d59b76ca9551f3ef487f`, the audio that recognition checked |
| `atlantic-cable.mp3` | 128 kbit/s for listening |
| `script.txt` | final script, 74 utterances, 3,887 words |
| `sources.md` | the 59 research sources with their acquisition status |

## Path

1. Gemini research on the topic: 59 sources, 54 available. Five of the "available" ones were block or maintenance pages; the acquisition classifier was corrected afterwards (`e5994839`).
2. Script (run `d753a374`, [script](../2026-11-23-atlantic-cost-budget/final.md), [costs](../2026-11-23-atlantic-cost-budget/accounting.json)): plan with two reviews, draft, listener and fact-check, one revision for four factual errors, rereadings returned `keep`. 57 generations, about $2.39.
3. Synthesis with Gemini `gemini-3.8-flash-tts`, voice `ru-ru-concierge-1`, five parts of 6,000 characters (audio run `7106ab42`).
4. Recognition of the whole master (Fish `transcribe-1-pro`) found an insertion absent from the submitted text: "Всё осложняется тем, что крюка надо два… Это победа" (26:17–26:36). Part 5 was re-synthesised and the master reassembled from the new take.
5. The user listened to the findings and confirmed two artefacts: "Мэтью" (4:19) and "Теперь о весе. Миля…" (7:12). Both phrases were replaced locally with neighbouring context; the recognised text of each inserted phrase matched the script.
6. The user listened to both replacements and the new part 5 and found them acceptable.

## Cost

Amounts come from receipts and published rates, not provider invoices.

| Stage | USD |
|---|---:|
| Script | ≈ 2.39 |
| Synthesis: 5 parts + re-synthesis of part 5 | 0.437 |
| Local replacements, synthesis of two phrases | 0.007 |
| Recognition of the full master, 3 × ≈ 28.6 min | ≈ 0.51 |
| Recognition to localise the two replacements | < 0.01 |
| **Total for this episode** | **≈ 3.35** |
| Avoidable: full re-synthesis `ecbe1304` and its recognition | ≈ 0.56 |

Gemini research returned no amount and is excluded. Two of the three full recognitions are no longer needed after later changes: verification now transcribes only re-synthesised parts (`d0a65f56`) and the inserted phrase (`84265708`).

## Product fixes made along the way

- Numbers written as digits and as words are compared through `num2words` (`b6b7a35d`); findings receive a route: automatic repair, user review or technical report only (`f7f3c99c`).
- The episode re-synthesises parts with foreign text itself and assembles the master from the new take (`03c4e9d3`, `6c63fb1f`).
- A local replacement is selected by its finding rather than by the review clip time, which starts 1.5 s before the word (`2880bc50`).

## Not verified or not done

- There are no show notes, show-notes review, transcript artefact, AudioQA or acceptance record, all of which `ReleaseManifest` requires. Acceptance by ear is recorded only in this report; the native `accept` command was added later.
- No detector covers distorted audio in correctly recognised words: a person found the artefact on "Теперь".
- The duration is 1:27 below the requested 30:00 minimum, although both final script readings returned `keep`.
- Part repair was exercised on this episode through a temporary script with one extra attempt; the built-in episode loop is covered by tests.
