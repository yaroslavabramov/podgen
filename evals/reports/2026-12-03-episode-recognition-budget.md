# Episode recognition budget

New verification runs share an episode-wide reservation ceiling. The render journal counts each delivery intent at the exact submitted PCM duration and pinned minute rate, rounding up to $0.000000001. A provider rejection or an uncertain response keeps its reservation. A resumed result and a composed recognition require no new delivery. Saved legacy audit manifests keep their original contract.

A PostgreSQL regression simulated a 45-minute master at $0.006/minute. The master reserved $0.27. An 18-minute retake and its authorized retry brought the total to $0.486, so a subsequent 3-minute retake was blocked before sending. A concurrent call hit the render lock, and resuming the master and the blocked audit sent no duplicate requests.

## Render-stage measurement

The production integration fixture rendered five parts, repaired one part, and composed the final master recognition. Both runs used the same mocked providers, real PostgreSQL, local object storage and FFmpeg. The baseline used the original audio and fidelity submission code. Raw counters are in `tmp/episode-recognition-budget/`.

| Render-stage metric | Baseline | Shared budget |
| --- | ---: | ---: |
| SQL statements | 2,305 | 2,304 |
| Synthesis / recognition submissions | 6 / 2 | 6 / 2 |
| Composed recognitions | 1 | 1 |
| Repository bytes read | 37,934,757 | 37,935,288 |
| Repository bytes staged | 25,029,012 | 25,029,543 |
| Repository bytes published | 10,112,664 | 10,112,841 |
| Render-stage wall time | 8.44 s | 8.45 s |
| Process peak RSS | 1.21 GB | 1.07 GB |

Admission queries only the indexed references to the current run's budget. Each query sums that run's prior submit intents without reading audio blobs. The RSS and wall time are single observations. The 45-minute test exercised budget arithmetic and delivery state with a simulated duration. Full-size audio resources and real Fish billing remain unverified.
