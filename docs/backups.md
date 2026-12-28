# Backups and restore

## What protects the data on Render

The Blueprint's database (`insightos-db`, plan `0.1c-256mb`) is a paid instance, so Render
backs it up continuously for **point-in-time recovery**: the past 3 days on a Hobby workspace,
7 days on Pro or higher. Render can also make a **logical export** (a `.dir.tar.gz` archive) on
demand from the database's Recovery page; exports are kept for 7 days. Free databases get
neither. (Source: https://render.com/docs/postgresql-backups, read 2026-12-28.)

**You cannot take your own `pg_dump` with the app's database user.** Every tenant table uses
FORCE ROW LEVEL SECURITY, which binds the tables' owner too, so `pg_dump` stops with "query would
be affected by row-level security policy". That is the isolation working: the app's role can
never read across merchants. Use Render's backups, or dump with a superuser/BYPASSRLS role
elsewhere.

## Restoring after data loss

Point-in-time recovery never overwrites the original; it creates a new database.

1. Render dashboard → `insightos-db` → **Recovery** → choose a time before the incident (not
   within the last 10 minutes) and a name, e.g. `insightos-db-restored`. Keep the same plan.
2. When it is available, run the drill against it to check it before switching (below).
3. Point the API and worker at it: set `DATABASE_URL` on both services to the new instance's
   internal connection string (Environment tab), then redeploy. The Blueprint wires
   `DATABASE_URL` from `insightos-db`; if you sync the Blueprint later, update `render.yaml`
   first so the sync does not point the services back at the old database. The pre-deploy step runs migrations and
   the row-level security check on the restored database.
4. Check `/api/v1/ready`, sign in, and open a store's dashboard.
5. Only then suspend or delete the old instance.

Anything written after the recovery time is lost; tell affected merchants to re-import.

## The drill

`scripts/backup_drill.py` restores a backup into an empty database and proves it is usable:
the restore completes; the schema is at this checkout's Alembic head and matches the models;
every table has the same row count as the source; every tenant table still has row-level
security enabled and forced with the same policies; and a role without BYPASSRLS sees no tenant
rows with no workspace bound and exactly one workspace's rows with it bound.

```bash
# Local: dump the dev database, restore into a scratch database, verify, drop it.
apps/api/.venv/bin/python scripts/backup_drill.py --source "$DATABASE_ADMIN_URL" \
    --pg-container insightos-postgres

# A Render export (extract it first) restored into an empty database, compared with production:
tar -zxf 2026-12-28T10_00Z.dir.tar.gz
apps/api/.venv/bin/python scripts/backup_drill.py --source "<production URL>" \
    --dump ./2026-12-28T10_00Z --target "<empty scratch database URL>"
```

Against production, the source connection is bound by row-level security, so tenant-table
counts read 0 on both sides; the schema, RLS and isolation checks still apply. The script needs
Postgres 16 client tools on PATH, or `--pg-container` to use the ones in a Docker container.

**Last local drill (2026-12-28):** 24 tables, 146,963 rows; dump 0.4 s, restore 1.3 s; all five
checks passed ([drill-local.json](backups/drill-local.json)).

Run the drill before launch against a real Render export, and again every quarter or after any
migration that touches row-level security.
