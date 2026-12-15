# Interface operation probe

Run from the repository root, against an explicitly selected local installation:

```sh
uv run --project backend python backend/benchmarks/web_interface/probe.py \
  --config /absolute/path/podgen-web.local.json --out tmp/web-interface/probe.json
```

By default this is read-only. It starts no worker and performs no provider calls.
Use `--episode <run-id>` to select recordings and `--media` to measure first/reused
waveform and transcript reads. `--media` may persist a content-bound RMS derivative;
it never alters the audio or production state. PCM bytes read are counted separately. It measures
complete HTTP responses, including authorization, SQL, stored content resolution,
serialization and range response bytes. Python allocation peaks come from
tracemalloc and include the in-process test HTTP client; they are not process RSS.
Object-store counters cover `FileObjectStore.read`; range bodies are streamed by
FileResponse and counted separately in `response_bytes`.

Use isolated seeded databases to compare catalog/history sizes. Do not insert
benchmark rows into production. Timings are diagnostic single samples, not
latency guarantees. Conclusions belong in `evals/reports/`; raw outputs in `tmp/`.
