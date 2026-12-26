# Managed sign-in lab

This is a loopback integration lab for Odoo **development** records. It uses a separate PostgreSQL database, an HTTPS Gunicorn process, a worker, a scoped JSON feed and a local Dex OpenID Connect provider. No cloud account is required. Only the publisher needs Docker access to Odoo. It runs the existing development read-only query and removes email addresses. The web service and worker read the exported file, reject stale or mixed-company feeds and cannot select another company through HTTP.

## First setup

Use a fresh company profile. Stop any previous server for that profile. Keep the unauthenticated development dashboard off shared machines. Run from the repository root with the virtual environment active and Docker, OpenSSL, Chrome and local Ollama available. Change 1 to an authorized Odoo development company. Each shell below needs the same company ID and virtual environment.

```sh
umask 077
export FLOW_COMPANY_ID=1
export FLOW_UID=$(id -u)
python -m pip install -r requirements-managed.txt playwright
python provision_lab.py
root=local/company-$FLOW_COMPANY_ID
test -e "$root/storage.env" || printf 'FLOW_PG_PORT=55441\nFLOW_PG_PASSWORD=%s\n' "$(openssl rand -hex 28)" > "$root/storage.env"
docker compose --env-file "$root/storage.env" -p flow-pilot-$FLOW_COMPANY_ID -f compose.storage.yaml up -d --wait
python storage.py init
python storage.py migrate
python storage.py activate
docker compose -p flow-identity -f compose.identity.yaml up -d
```

Choose an unused PostgreSQL port for each deployment. Run setup only once. To restart the containers use the two Compose commands with the same variables. Start these processes in separate terminals, in order.

```sh
python feed.py --watch
FLOW_FEED=1 python jobs.py
./launch-managed.sh
```

The publisher refreshes every minute. A missing feed or a snapshot older than 150 seconds blocks changes. Inspect `python pilot.py status` for worker and sync health. Restart a failed publisher and check the last successful refresh. Manual sync reads the latest export. An empty successful export means no overdue invoices in scope.

## Try the lab

Run `python validate_managed.py` to check authentication, company scope, restricted routes and logout. Run `python validate_managed.py --open` to open a separate Chrome session at https://localhost:8443 with just the two lab public keys pinned. Use a generated account from the private lab-passwords.json in the profile. Never paste passwords into chat. Do not disable browser verification globally. The lab certificates expire after 30 days. Replace certificates and keys before expiry and restart both services. The in-memory Dex provider loses sessions and signing keys on restart.

Open **Odoo workspace** to sign out. FinanceFlow sessions expire after 15 minutes or earlier at token expiry. The upstream identity session is separate. One Gunicorn worker holds the sessions. Restarting it signs everyone out. The lab allows verified email addresses mapped to roles in oidc.json. Audit identities derive from issuer and subject. Remove an entry to deny further requests. Restart after adding users or changing roles. Basic login is unavailable for managed profiles.

## Encrypted backups

Select the profile first. For the development database unset FLOW_COMPANY_ID and use a distinct key such as development.key. Keep the key outside the repository. Generate it once.

```sh
key="$HOME/.config/financeflow/$FLOW_COMPANY_ID.key"
python backup.py keygen --key "$key"
archive=$(python backup.py create --key "$key") &&
python backup.py drill --key "$key" --archive "$archive"
```

The tool encrypts a custom-format pg_dump using Fernet in memory. It accepts dumps up to 64 MiB after collection. Use it only with small databases. The drill authenticates the archive before restoring to a new disposable database on the same cluster, counts records and drops that copy. Never restore an untrusted dump. The archive excludes the identity provider, configuration, roles and keys. These require separate recovery plans. Archive files remain under the profile's backups directory. Keep an independent protected copy of the key and schedule encrypted off-host backups before any deployment. Existing SQLite copies and earlier dumps remain unencrypted.

## Evaluate

`python evaluate_agent.py --development-feed` pairs invoice amounts, currencies and due dates with synthetic messages and credits. It substitutes customer names and references. For independently approved, de-identified examples use `python evaluate_agent.py --approved-jsonl local/approved.jsonl`. Supply one object per line, for example

```json
{"reply":"You charged us twice.","credits":[],"expected":"Dispute"}
```

Use anonymized integer credit IDs. Allowed outcomes are Draft, Review, Promise, Match and Dispute. The JSONL test evaluates routing on a fixed invoice. It omits reply text from output and sends replies to local Ollama. Disable external tracing. Review incorrect drafts, matches and missed disputes individually.

## Limits before rollout

- The local accounts and self-signed certificates are for development. Register a confidential client with the organization's provider, enforce MFA there, replace the lab issuer and role mapping, deploy trusted certificates and adapt the fixed loopback origin and callback for the intended host. Test revocation and email reassignment. Never deploy the lab passwords or Dex fixtures.
- On a single workstation the publisher, worker and web process share OS privileges. Run them under separate identities with a read-only feed mount for consumers. Replace the development publisher with a least-privilege Odoo service account subject to Odoo record rules. Keep Docker, admin credentials and backup keys away from the consumers.
- Add supervised restarts, centralized audit and incident monitoring, off-host recovery and an independent business review. The lab has no public listener, production identity integration or approved customer benchmark.
