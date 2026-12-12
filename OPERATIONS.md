# Operating the preview

Run Compose commands with sudo from `/opt/healthhub-test`, or substitute your
release directory. Do not print `.env` or secret JSON files into support tickets.

## Status and restarts

```sh
cd /opt/healthhub-test
sudo docker compose -f compose.test.yaml ps
sudo docker compose -f compose.test.yaml logs --tail 50 api reports
sudo docker compose -f compose.test.yaml restart reports
```

Review logs before sharing: they can contain operational paths and error details.
Stopping with `down` preserves bind-mounted data. Never remove data directories
to fix an application or installer error.

## Imports

Start with [the synthetic example](examples/README.md). For your own export,
upload it securely, install a copy in the incoming folder with owner 10001 and
mode 0600, then invoke the same importer command with your chosen filename.
Data imports can run for a long time; use a persistent terminal session. The
importer supports retry deduplication, but an interrupted import restarts reading
the archive rather than resuming at a saved XML position.

## Backups

A database dump alone does not recreate cluster roles, passwords, or application
configuration. Keep the protected `config` directory and installation metadata
with your backup plan, and use an encrypted off-server destination. Treat every
backup as sensitive health data. A backup on the same disk is only a local copy.

Example database dump on the default data mount (run from the release directory):

```sh
sudo bash -c 'set -euo pipefail; umask 077; set -o noclobber; docker compose -f compose.test.yaml exec -T db pg_dump -U postgres -d healthhub -Fc > "/srv/health-data-hub/backups/postgresql/healthhub-$(date -u +%Y%m%dT%H%M%SZ).dump"'
```

Check the command's exit status and validate the archive with PostgreSQL 16
`pg_restore --list`. A partial dump after an error is not a valid backup.
Database dumps omit imported archive files and generated report/state files.
Choose and document which of those you must retain, along with configuration.

## Recovery

The project has verified a restore into a separate database on the same cluster,
including table contents, object permissions, sequences and selected API results.
A fully automated fresh-host recovery is **not yet supplied**. Do not claim that
the install wizard restores an existing installation or that installing fresh
credentials will match an old database backup.

Rehearse recovery in a disposable isolated environment. Preserve the source
installation, recreate the required database roles/configuration, restore to a
separate target, check ownership and grants, then compare data and API behavior.
Do not point the live app to the recovery target until those checks pass.

## Updates

This preview supports fresh installation and resuming the same release only.
Do not replace a running release directory or edit `installer-state.json` to
bypass its checks. Record the installed version/digests and back up before any
planned upgrade. A supported upgrade needs explicit schema compatibility,
migration and rollback instructions; those are a later milestone. There is no
automatic `latest`-tag updater in this distribution.
