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

## API tokens and phone setup

For Docker Desktop installations, use the [Mac token command](MAC-LOCAL.md#display-an-api-token).
`show_token.py --config /run/runtime.json` supports a mounted API configuration
without Rocky installer state; execute it as user 10001:10001 (the configuration owner) inside the API container.
The path ends in `.json`, not `.jsonl`. The Mac guide includes a complete command,
read-versus-sync guidance and a diagnostic that checks the file without printing
credentials. ZIP imports do not require manually retrieving an API token.

The installer generates two separate bearer tokens for this installation.
Use a private interactive SSH session on the server. Select only the token
you need and confirm the prompt. The value remains in terminal scrollback.
Running the command again retrieves the same token without changing credentials.

| Command from the release directory | App field | Access |
| --- | --- | --- |
| `sudo python3 show_token.py read` | Read-only bearer token | Read health data, including running workouts |
| `sudo python3 show_token.py sync` | Workout sync bearer token | Submit workout changes to `POST /v1/sync/workouts` |

These are installation-wide credentials. Keep them out of logs, screenshots
and support messages. Enter the token value alone without a `Bearer ` prefix.
The separate iOS app stores the two values in Keychain.

**Verify the server first.** The current iOS build uses a fixed API address.
Do not enter these tokens if the displayed API host belongs to another server.
Phone access requires an app configured for your host and a trusted HTTPS
endpoint reachable from the phone. The SSH-only installer does not provide
that endpoint. A workstation tunnel does not make its localhost URL available
on an iPhone.

## Imports

Start with [the synthetic example](examples/README.md), which explicitly skips
weather. For a personal export, securely upload the ZIP to a private directory
on the host. With the default mount and a file at `~/health-upload/export.zip`,
run the following from the release directory to use the saved weather choice.

```sh
sudo install -d -o 10001 -g 10001 -m 0700 /srv/health-data-hub/imports/incoming
sudo install -o 10001 -g 10001 -m 0600 ~/health-upload/export.zip /srv/health-data-hub/imports/incoming/export.zip
sudo docker compose -f compose.test.yaml --profile tools run --rm importer healthhub-ingest /imports/incoming/export.zip --parse-routes
sudo docker compose -f compose.test.yaml restart reports
```

With weather enabled, each successful import looks up conditions for eligible
workouts from that import. Append `--no-enrich-weather` to the importer command
to skip an archive. Workouts need a timestamp and valid route coordinates.
Weather failures do not roll back an otherwise successful import.

On an opted-in installation, retry missing weather across **all imports** with
the following command. This can send coordinates, dates and times from older
archives to Open-Meteo, including imports previously run with weather skipped.
Add `--limit 5` for a small trial or `--workout-id ID` for a specific workout.

```sh
sudo docker compose -f compose.test.yaml --profile tools run --rm importer healthhub-enrich-weather
sudo docker compose -f compose.test.yaml restart reports
```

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
