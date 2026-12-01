# Interface operation probe

Run from the repository root, against an explicitly selected local installation:

```sh
uv run --project backend python backend/benchmarks/web_interface/probe.py \
  --config /absolute/path/podgen-web.local.json --out tmp/web-interface/probe.json
```

This is read-only. It starts no worker and performs no provider calls. It measures
complete HTTP responses, including authorization, SQL, stored content resolution,
serialization and range response bytes. Python allocation peaks come from
tracemalloc and include the in-process test HTTP client; they are not process RSS.
Object-store counters cover `FileObjectStore.read`; range bodies are streamed by
FileResponse and counted separately in `response_bytes`.

Use isolated seeded databases to compare catalog/history sizes. Do not insert
benchmark rows into production. Timings are diagnostic single samples, not
latency guarantees. Conclusions belong in `evals/reports/`; raw outputs in `tmp/`.
