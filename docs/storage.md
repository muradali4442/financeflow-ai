# PostgreSQL and background investigations

## First installation or migration

Run from the repository root with Docker Compose and your Python virtual environment active. Stop the old dashboard, workers and any other writers first. Archive the existing local directory securely. Skip setup if this profile already has a postgres.active marker.

```sh
python -m pip install -r requirements.txt
umask 077
mkdir -p local
test -f local/storage.env || echo "FLOW_PG_PASSWORD=$(openssl rand -hex 28)" > local/storage.env
docker compose --env-file local/storage.env -f compose.storage.yaml up -d --wait
python storage.py init
python storage.py migrate
python storage.py activate
python app.py
```

Use `python app.py --odoo` for the configured Odoo workspace. The dedicated container listens on loopback port 55438. Keep its named volume and protect local/storage.env and local/postgres.json. Removing volumes with `down -v` destroys the database.

Initialization creates a non-superuser login. Migration copies cases, investigations, daily operations and audit records from existing SQLite files into separate workspace schemas. Activation checks the records again before writing local/postgres.active. Keep the originals for recovery. The dashboard, CLI and tool server use the marker and surface connection failures instead of switching back to stale files.

For a [company pilot](pilot.md), export FLOW_COMPANY_ID before running any Python commands. Substitute local/company-N for local throughout, replacing N with the company ID. Use a separate Compose project with `-p flow-pilot-N` on every Compose command and add an unused FLOW_PG_PORT to that profile's storage.env before setup. Keep development credentials separate. Company profiles use only the Odoo workspace.

## Worker operations

The dashboard supervises a child worker. Restart the dashboard after a host restart. To manage the worker independently, launch the dashboard with `FLOW_EXTERNAL_WORKER=1 python app.py --odoo` and run `python jobs.py` with the same profile under a process supervisor.

Active workspaces schedule checks every minute. Approve an investigation in Ask FinanceFlow, close the panel and inspect Recent investigations for progress. A stale heartbeat warrants checking the process and database connectivity.

Workers claim jobs with SKIP LOCKED and renew a 30-second lease every eight seconds. An expired lease allows recovery after a crash. A claim token prevents a previous worker from completing a reclaimed job. Execution is at least once. Transient errors allow up to three attempts. Review persistent failures before resubmitting. A hung task that keeps renewing its lease may need operator intervention. Keep email delivery, payment posting and other irreversible actions outside this queue.

## Backup and restore drill

Protect dumps as customer data. Use a fresh database name for each drill. This example assumes the same cluster with the application role already present.

```sh
umask 077
storage_exec() { docker compose --env-file local/storage.env -f compose.storage.yaml exec -T storage "$@"; }
backup="local/backup-$(date +%Y%m%d-%H%M%S).dump"
storage_exec pg_dump -U postgres -Fc financeflow > "$backup" &&
storage_exec createdb -U postgres flow_restore_check &&
storage_exec pg_restore -U postgres --exit-on-error -d flow_restore_check < "$backup"
```

Compare restored cases, reports, audit rows and jobs against the backup snapshot. Keep workers disconnected from the restored database until pending jobs have been reviewed. Schedule encrypted off-host backups and regular restore drills before using live company data.

## Revert to SQLite

Pause new requests, drain jobs and stop all writers. Run `python storage.py export --destination local/rollback-YYYYMMDD` with a fresh path. Export checks for pending work and verifies the copied business records. Queue and worker state stay in PostgreSQL. Archive the old SQLite files including any journals, then copy the verified cases.db and odoo.db files for the applicable workspaces into the profile directory. Move postgres.active aside last. Restart and verify the dashboard before accepting writes. Retain the PostgreSQL volume. Once SQLite receives new writes, reconcile them before any future cutover.
