# Load benchmarks

`scripts/benchmark.py` drives a running API and worker over HTTP, like the web app: it signs up,
imports the 100k-line reference dataset, checks the totals against the CSVs, then times the
dashboard, exports, jobs, analyst questions and deletion of the import (PRD §14 targets).

```bash
python scripts/generate_demo.py --out data/raw/synthetic_100k --orders 50000 --days 365   # 100,028 lines
python scripts/benchmark.py --api http://localhost:8000/api/v1 --data data/raw/synthetic_100k \
    --out docs/benchmarks/latest.json
```

Start the API under test with `ANALYST_QUESTIONS_PER_MINUTE=1000 ANALYST_QUESTIONS_PER_HOUR=10000`:
the analyst section asks 18 questions in a row, past the default per-user limit.

## Results (2026-12-28, 100,028 order lines)

Two runs: **local** (API and worker on an Apple-silicon Mac) and **Render-like** (the production
Docker images capped at `--cpus=0.5 --memory=512m`, the `0.5c-512mb` plan in `render.yaml`, with
`STORAGE_BACKEND=database` as on Render). Postgres and Redis ran locally in Docker for both.

| Measure | Local | Render-like | PRD target |
|---|---|---|---|
| Import ready (upload + validate + commit) | 22.2 s | 29.2 s | ≤ 5 min |
| Totals reconcile with the CSVs (orders, units, net sales) | yes | yes | exact |
| Store refresh after import (metrics, forecast, anomalies) | 1.9 s | 3.6 s | |
| Dashboard p95, 30 days / full year | 0.013 s / 0.056 s | 0.017 s / 0.129 s | ≤ 2 s |
| Dashboard p95, 10 clients at once | 0.27 s | 1.29 s | ≤ 2 s |
| Forecast job / anomaly job | 0.55 s / 0.57 s | 0.55 s / 1.07 s | ≤ 10 min |
| Analyst p95 (rule-based engine) | 0.029 s | 0.024 s | ≤ 12 s |
| Delete the whole import (FR-08) | 6.4 s | 10.5 s | |
| Peak memory, worker / API | | 287 MB / 225 MB of 512 MB | |

Full figures: [local-100k.json](local-100k.json), [render-like-100k.json](render-like-100k.json).

The analyst figures are for the rule-based engine; with Claude, answer time is dominated by the
model (typically several seconds) and has not been measured here (no API key).

## What the benchmark found

- **Imports were killed for memory on the Render plan.** At 512 MB the worker's commit was
  killed by the out-of-memory killer on all three attempts and the import stayed "processing"
  forever. The commit and metric rebuild now stream rows and write in bulk (peak 781 → 230 MB
  in isolation), and a worker killed mid-job now retries or fails the job and unlocks the import.
- **Deleting an import took 53 s** at Render limits, row by row, with Postgres scanning a whole
  store for every cascaded foreign-key check. Set-based deletion plus two indexes matching the
  composite foreign keys (migration `0009_fk_lookup_indexes`) brought it to 10.5 s.

The 10-client figure on the Render-like run is CPU-bound at half a core; it is still within
target, and `WEB_CONCURRENCY` or a larger plan is the lever if more merchants share one instance.
