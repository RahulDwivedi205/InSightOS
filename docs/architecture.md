# Architecture

```mermaid
flowchart LR
    browser["Merchant's browser"] -->|HTTPS| web["Web app<br/>Next.js on Vercel"]
    browser -->|"HTTPS, JWT"| api["API<br/>FastAPI on Render"]
    api -->|"SQL as a role bound by RLS"| db[("Postgres 16<br/>tenant tables: FORCE RLS<br/>uploads in stored_files")]
    api -->|"enqueue (job id, workspace id)"| redis[("Redis<br/>job queue, rate limits,<br/>LLM spend counter")]
    worker["Worker<br/>RQ on Render"] -->|dequeue| redis
    worker -->|"SQL, workspace bound per job"| db
    api -->|"aggregated tool results + question"| claude["Claude API<br/>(analyst)"]
    api -->|"reset / verify links"| resend["Resend<br/>(email)"]
```

**Request path.** The browser loads the web app from Vercel and calls the API directly with a
short-lived JWT (refresh tokens are stored only as hashes). Every tenant table in Postgres uses
FORCE ROW LEVEL SECURITY; the API binds the authorised workspace on its database session before
any query, so a missing `WHERE` cannot leak another merchant's rows.

**Background work.** Validation, commits, metric refreshes, forecasts and anomaly scans are RQ
jobs. A queue message carries only the job id and workspace id; the worker re-reads the job row
under RLS. A worker killed mid-job (out of memory, redeploy) is detected: the job is retried or
failed and the import unlocked, never left "processing". Each day the worker also runs data
retention (`app/retention.py`).

**Analytics and models.** Analytics screens read a per-store columnar cache of order facts
(`StoreFacts`, keyed by data version), so filters and comparisons are numpy masks rather than
new SQL. After every import the refresh job retrains forecasts (ETS and seasonal baselines vs
XGBoost, promoted only if it beats the strongest baseline on a locked test window), runs the
anomaly detectors and rate monitors, and refits customer segments, churn and basket models; each
run is a `model_runs` row with its evaluation, which the Models screen shows as recorded.

**Live demo.** A seeded synthetic workspace (`is_demo`) that guests join as viewers through
`POST /auth/guest`. Every write route already requires editor or owner, so guests are read-only by
the same checks as any viewer; the analyst uses only the rule engine for them (no LLM spend).

**Analyst.** With an Anthropic key, Claude answers by calling fourteen read-only, tenant-scoped
tools. It sees aggregated results (totals, rankings, forecasts), never raw orders or customer
details. Every number and date in its answer is checked against the tool output; an answer that
fails twice is replaced by the rule-based engine's. Without a key, past the monthly budget, or
for questions outside the data (traffic, ad spend), the rule-based engine answers. Questions are
rate-limited per user.

**Files.** On Render, accepted uploads and model files live in Postgres (`STORAGE_BACKEND=database`)
so the API and worker need no shared disk. Raw uploads are deleted after 30 days; committed
sales data stays until the merchant deletes the import or the workspace.

**On Vercel** ([deployment-vercel.md](deployment-vercel.md)) there is no worker: the same jobs run
inside the API request that starts them, uploads arrive in parts of at most 4 MiB, and Vercel
Cron triggers retention. Everything else above is unchanged.
