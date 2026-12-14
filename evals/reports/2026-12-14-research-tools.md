# Research tool audit, 14 December 2026

All 113 archived requests offering search in the three hour-plan experiments lost both
the semantic cross-language explanation and the warning about shared text. Exa contributed
43 requests including retries, Gemini 40 and Valyu 30. These are submitted request bodies,
not counts of searches or completed calls. The query field still allowed questions in any
supported language. The traces alone cannot attribute keyword-heavy searches to this omission.

The report adapter introduced in `e067ff4f` replaced the complete description when it changed
the meaning of M references. That also erased the passage grouping guidance added in
`05b7d855`. Validating equal requests across providers left this shared defect invisible.

New runs pin `research-tool-instructions/1`. The catalog separates capabilities, scopes,
grouped results, paging and fact-review history. The same argument model is used for search
execution and declaration. The two transports keep the guide on continuation. State saving
now agrees with batching, history and report readers specify page limits and the catalog
entry includes the initial version. Source-only review retains search guidance without M
actions. Recording omits the unusable source catalog link and keeps selected material.

The line researcher uses web search and `read_url` independently of the retained corpus.
Its normal requests preserve both tools. Reader review and dedicated plan qualification,
judgment and polish stages have no document tools. No generation, TTS or external search
was purchased. Query choices, passage quality and elapsed time with live providers remain
unmeasured.

## Offline checks

The control was `edfe093d`. Replaying the three manifests matched all 113 archived tool
arrays. A separate comparison of 132 historical combinations of profile, stage, provider,
scope and paging matched the control digests. The product tests use fixtures from the
repository. Raw comparisons and measurements are in `tmp/2026-12-14-tools-audit/`.

| Complete local operation | Control | New |
| --- | ---: | ---: |
| Plan preview, UTF-8 bytes | 35,916 | 35,890 |
| Writer preview, Messages bytes | 83,410 | 83,426 |
| Fact review preview, UTF-8 bytes | 58,346 | 57,969 |
| Serialized pinned contract, bytes | 14,265 | 16,970 |
| Recovery workflow, SQL statements | 6,158 | 6,158 |
| Native requests to local transport, including counts | 35 | 35 |
| Repository object bytes read | 5,428,902 | 5,410,278 |
| Repository object bytes published | 3,511,911 | 3,501,774 |
| Process peak RSS, bytes | 1,208,238,080 | 1,260,716,032 |

The extra stored declaration freezes the fact review variant. One and 1,000 simulated
history items both changed the serialized plan continuation by −26 bytes. Search and
index configuration stayed fixed. The PostgreSQL measurement ran the fact-review case
of `test_research_credit_audit_runtime.py` through handoff, refusal, recovery, recheck and
completed replay. The replay made no additional provider calls. Object counters exclude
cached Unicode projection reads. Peak RSS is a single process high-water mark per run,
so the observed increase of about 50 MiB needs repeated measurement for attribution.
