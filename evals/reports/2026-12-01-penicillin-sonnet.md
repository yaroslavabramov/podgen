# How Penicillin Was Discovered — Sonnet 5.5 and Opus 5.5

The Sonnet draft is complete. The first scheduled editorial reading timed out with an unknown provider outcome, leaving the factual reading and revisions pending. This is a draft comparison with a separate reference to the edited Opus script.

## Controls

Both recordings used the same research packet, accepted plan, hosts and turn-by-turn recording format. Pavel's first model request had identical instructions and input. The model ID and request metadata differed. Each main run allowed two editorial revisions. The writing-cost comparison excludes the planning that Sonnet inherited from Opus.

## Drafts

| Measure | Sonnet | Opus |
| --- | ---: | ---: |
| Completed generations | 100 | 73 |
| Input tokens | 1,805,317 | 1,404,473 |
| Cached input tokens | 1,712,866 | 1,349,152 |
| Output tokens | 27,782 | 41,324 |
| Draft cost from completed receipts | $0.677532 | $1.367779 |
| Spoken turns | 71 | 71 |
| Words | 5,416 | 4,305 |
| Anna's words | 1,799 (33.2%) | 905 (21.0%) |
| Question marks in Anna's lines | 64 | 28 |
| Anna's lines starting with «Подожди» or «Погоди» | 10 | 4 |
| Estimated duration at 150 words per minute | 36:06 | 28:42 |

Sonnet gives Anna more room to test what Pavel says. She asks what determines the size of the clear zone on the agar plate (turn 8) and points out that the reported number of D-Day doses and the monthly output in units measure different things (turns 54–58). In the scenes about army pilots, the factory and the doses, Pavel answers one question and Anna has to ask the second again. Opus establishes Anna's character faster and gives the episode several memorable callbacks. Examples include «Удиви меня» in the opening, the contrast between Heatley's dry diary and the night with the mice, and Anna's joke about the bowls, urine and corn waste.

Some of Sonnet's questions expose problems that remain in the draft. In turns 29–31, Pavel corrects himself on the order of the early treatments and leaves the initial Elva Akers trial unnamed. The bicycle story remains in turns 23–25. Opus's fact editing removed it. Sonnet's repeated discussion of recognition near the end dilutes Anna's sharp line, «Три фамилии на афише, а за ними цех». The edited Opus script ties back to «Удиви меня» and ends with the crates arriving in Normandy. The rendered Opus audio runs 28:53.4.

## Editorial status and accounting

The standard Sonnet reader request was sent at 11:38:27 UTC. The connection timed out 30 minutes later with no response ID, receipt or completed reading. The frozen request runs synchronously with storage disabled. No second editorial request was sent because the original may have run. The journal holds a $0.163893 reservation for this request with unknown actual usage. The $0.677532 draft figure covers confirmed Sonnet generations. The $0.841425 accounting total includes the outstanding reservation.

Opus finished its two standard rewrites with mandatory work still open. Its separate third, local revision reached a keep recommendation in both readings. The finished Opus script is available as a comparison for the recorded dialogue. Sonnet has no edited script to compare at that stage.

## Recovery

The first transport failure happened during the token count for turn index 13. The archive represented the absent HTTP response as a zero-length object. It shared a byte identity with empty source objects and caused 98 further hashes to become classified, blocking generation access to the research packet. The projection was corrected in a separate copy after a reachability check. The check retained 8,428 independently protected identities and the existing access restrictions. A genuine future protection witness still protects matching bytes. The original database and receipt entries were preserved.

Generation resumed at index 13. The 13 earlier responses match the original export byte for byte. The retried request at index 13 differs only in metadata. At index 93, Sonnet put a standalone `[SILENT]` control after two paragraphs of speech. The addressed interpretation `recording-listener-standalone-terminal-silence/1` retained both spoken paragraphs verbatim and removed the trailing control from the spoken script. The original response, the interpretation event and both checksums remain in the archive. Both recoveries preserved every completed generation.

The Sonnet journal recorded 101 count attempts and 100 successful counts. The one unconfirmed count belongs to the transport failure before generation. The journal holds 7,953,082 bytes of generation requests and 182,884 bytes of raw generation responses. Count traffic added 8,069,646 bytes of requests, including the failed request. The sum of completed generation receipts matches the draft's accounting projection.

Commit `fc14fe7b` restores a conversation across attempts and accounts for each completed turn once. The PostgreSQL regression test covers two consecutive count failures, three unique paid-turn receipts and a repeat call after completion.


## Operational measurements

The first successful restart spent 12.6 seconds on local checks and replay before submitting turn index 13. The restart after the listener control interpretation spent 67.3 seconds locally before submitting index 94. The exported Sonnet archive, including the failed reader call, occupies 40,321,361 bytes. The resumed Python process peaked at 214.5 MiB RSS in five-second samples. During the sampled window the copied database recorded 4,646 committed transactions and 12 rollbacks, including monitoring reads and export. Exact SQL statement counts and a comparable historical Opus resource baseline were unavailable.

## Authorized second editorial submission

A later request authorized one new reader submission for the full Sonnet draft. The standard addressed retry used the same GPT-6.1 Terra profile and the original 71 lines. The live and exported script were identical. The actual provider wire differed from the first submission only in attempt metadata. The identical count request returned HTTP 200 and 16,405 input tokens in 5.795 seconds.

The fresh TLS connection for generation terminated at the 480.341-second read timeout without an HTTP response header, response ID or verdict. The journal retained both attempts. Each carries a $0.163893 reservation with unknown actual charge. The second attempt added no confirmed cost to the $0.677532 Sonnet draft. No later generation was started. The Russian status report, raw request archive and cost breakdown are in `tmp/penicillin-sonnet-2026-12-01/reader-reread/`.

## Authorized background editorial reading

The next authorized reading used the committed background transport at `ced506a4` in a separate evaluation project. The editor received the same instructions, output schema and all 71 utterances in the same order. The reader-only project imported the draft and commission without source documents. Comparing the actual provider requests showed changes only to `background` and attempt metadata. Temporary provider retention was explicitly enabled under `openai-reader-background/1`, with `store=false`.

The single submit returned a queued response ID in 2.933 seconds. The journal persisted it before the first of 15 GET requests, all for that ID. The final response arrived after 200.444 seconds. The receipt records 16,397 input tokens and 13,906 output tokens, for $0.087252. The two earlier unresolved reservations total $0.327786 and remain separate.

The editor recommended `revise` with sequence-level edits. All ten findings were important and required. There were zero blocking or optional findings. The central requests were to vary repeated interruptions, resolve questions without a second prompt, tighten the claims about the assay and early treatments, and rebuild the ending as one progression. The draft's 5,416 words would require about 164–181 words per minute including pauses to fill the requested 30–33 minutes.

The product's exact quote validator rejected four anchors because their initial letters were lowercase. Each had a unique case-only match inside the specified utterance. The locally corrected copy passed the production schema, quote and audit checks. The ten findings, their anchors, the verdict and the revision scope are unchanged. The original response and the automatic rejection remain in the journal. The full Russian report, source draft, labeled corrections and raw provider archive are in `tmp/penicillin-sonnet-2026-12-01/reader-background/`.

## Reader-only Sonnet sequence revision

An explicitly authorized isolated arm passed the complete 71-line draft and ten real editorial tasks to Sonnet 5.5. The retained corpus and accepted plan matched their frozen digests. The author request included nine original report sections and ten exact native source passages mapped to the applicable assignments. It explicitly recorded the absence of an independent fact review. The main product's two-reading requirement was preserved.

The single counted generation used 52,505 input tokens and 13,078 output tokens for $0.262041. The reply arrived 90.27 seconds after submission. Standard sequence application validated four sequence replacements and 17 local edits and preserved content outside the authorized spans. The applied draft went from 5,416 to 4,461 words, from 71 to 57 utterances, and from ten to one repeated interruption openings. The estimated reading time at 150 words per minute is 29:44.

The five repeated question exchanges were streamlined, the opening of the clinical sequence distinguishes the earlier safety trial, and the closing returns to Alexander's fifth day. The revision still describes Miller's supply as half the national stock in two places despite the supplied passage's Merck-specific denominator. The timing of the repeated mouse experiments, the translated nickname for Mary Hunt, and a grammatical error in Alexander's introduction also need attention. The before/after scripts, ten-finding Russian comparison, raw receipt and application proof are in `tmp/penicillin-sonnet-2026-12-01/reader-only-revision/`.
