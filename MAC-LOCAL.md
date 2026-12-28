# Local deployment on an Intel Mac

Run the API, PostgreSQL, report scheduler, webhook receiver and dashboard as a
Docker Compose project on your Mac. The dashboard is available only on that Mac
at http://localhost:18080. The separate iOS app is not included.

## Validation status

An Intel Mac deployment was confirmed working on December 20, 2026 with:

- macOS 15.7.7, Intel x86_64
- Docker Desktop 4.103.0, Docker Engine 29.10.2, Linux amd64 engine
- Docker Compose v5.8.1
- Locally built backend and analytics images

The operator reported all five services healthy and confirmed the dashboard
opened. The startup command also included the authentication/database smoke
check. This guide captures that procedure in reusable files. Personal imports,
backup restoration, upgrades, and Apple Silicon have not been validated by this
Mac session. The established Rocky Linux installation remains separate.

## 1. Install Docker Desktop

Download **Docker Desktop for Mac with Intel chip** from
https://docs.docker.com/desktop/setup/install/mac-install/ . Install it in
Applications and start Docker Desktop. Use a supported macOS version.

In a new Terminal window, verify:

```bash
sw_vers -productVersion
uname -m
docker version
docker compose version
```

Expect `x86_64`, both Docker Client and Server output, and a `linux/amd64`
server. This profile uses volume subpaths; use a current Docker Desktop with
Compose support for `volume.subpath`. No host Python installation is needed.

## 2. Download and build

```bash
mkdir -p "$HOME/Projects" &&
cd "$HOME/Projects" &&
git clone https://github.com/trbail01/health-data-hub-self-hosted.git health-data-hub-local &&
cd health-data-hub-local &&
docker build -t healthhub-backend:local ./backend &&
docker build -t healthhub-analytics:local ./analytics
```

If macOS prompts for Command Line Tools when running Git, install them first.
If the checkout already exists, use it rather than cloning over it. Record
`git rev-parse HEAD` with your deployment notes so its source version is known.

```bash
docker image ls --filter 'reference=healthhub-*:local'
```

Both images should be listed. Builds require Internet access for base images
and dependencies. This builds the checked-out source, not a published release.

## 3. Configure fresh storage once

Do not run `install_rocky.py` on macOS. The following helper executes inside
Linux and applies Linux file ownership inside a Docker-managed volume.

```bash
cd "$HOME/Projects/health-data-hub-local" &&
docker volume create healthhub-local-data &&
docker run --rm \
  --user 0:0 \
  --network none \
  --entrypoint python \
  --mount type=volume,source=healthhub-local-data,target=/data \
  --mount "type=bind,source=$PWD,target=/setup,readonly" \
  healthhub-backend:local /setup/configure_local.py
```

Expect `Local storage and per-service credentials are ready.` Defaults are
**Running Stats**, **America/Chicago**, and weather enrichment disabled.
To choose a different timezone before initial setup, change the timezone in
`configure_local.py` and both timezone entries in `compose.local.yaml` together.

Passwords and tokens are generated inside the volume and are not printed.
Each runtime service receives only its own configuration directory. Original
administrative configuration remains in the root-only `config` directory.

This is a fresh-install helper, not an upgrade or repair command. It refuses
existing configuration instead of replacing credentials. If interrupted, keep
the volume and inspect the failure; do not delete it or rerun with bypasses.
Users who completed the earlier inline setup already have these directories
and must skip this step.

## 4. Initialize and start

```bash
docker compose -f compose.local.yaml config --quiet &&
docker compose -f compose.local.yaml up -d --wait --wait-timeout 180 db &&
docker compose -f compose.local.yaml --profile admin run --rm --no-deps initialize &&
docker compose -f compose.local.yaml up -d --wait --wait-timeout 240 api reports webhook dashboard &&
docker compose -f compose.local.yaml exec -T api python /app/runtime.py python /app/smoke_test.py &&
docker compose -f compose.local.yaml ps
```

PostgreSQL and Nginx images download on first use. Initialization creates the
schema and separate database roles. The smoke check exercises authentication,
permissions and synthetic ingestion inside a rolled-back transaction.

Expect `db`, `api`, `reports`, `webhook` and `dashboard` to be healthy. Open
http://localhost:18080 and expect **No running workouts yet** with the seasonal
theme controls. API health is http://localhost:18000/health.

## Display an API token

The original `show_token.py` default uses the Rocky installer's state file,
which does not exist in the Mac setup. Use its explicit configuration option
inside a one-off API container. This does not regenerate credentials or require
rebuilding the image. Run from the checkout containing the updated script:

```bash
docker compose -f compose.local.yaml run --rm --no-deps \
  --user 10001:10001 --entrypoint python \
  -v "$PWD/show_token.py:/tools/show_token.py:ro" \
  api /tools/show_token.py read --config /run/runtime.json
```

Enter `yes` at the prompt. Replace `read` with `sync` only when a client needs
workout upload access. The script prints only the requested token, not database
credentials. Run interactively without output redirection, and do not share the
token in screenshots or support messages. ZIP imports already receive their
credentials automatically and do not require copying either API token.

Operator checklist:

1. Run from `~/Projects/health-data-hub-local` so `$PWD/show_token.py` mounts the
   updated script. Obtain the updated checkout before using `--config`.
2. Use `read` for applications that query health data. Use `sync` only for
   applications that upload workouts; these are distinct credentials.
3. The exact configuration path is **`/run/runtime.json`**, ending in `.json`.
   A typo such as `/run/runtime.jsonl` produces `Cannot read the installed token`.
4. Enter `y` or `yes`. Copy only the resulting token into the intended client's
   token field, without the printed label or a `Bearer ` prefix. When constructing
   HTTP requests yourself, use the `Authorization: Bearer TOKEN` header instead.
5. Treat terminal scrollback and the clipboard as sensitive after displaying it.
   Do not paste the token into an issue, chat, screenshot or Git repository.

For convenience, the read-token command can also be pasted as one line:

```bash
docker compose -f compose.local.yaml run --rm --no-deps --user 10001:10001 --entrypoint python -v "$PWD/show_token.py:/tools/show_token.py:ro" api /tools/show_token.py read --config /run/runtime.json
```

If the exact command still fails, verify the mounted file without displaying its
contents:

```bash
docker compose -f compose.local.yaml run --rm --no-deps --user 10001:10001 --entrypoint python api -c 'from pathlib import Path; p=Path("/run/runtime.json"); print("Configuration exists:", p.is_file()); print("Permissions:", oct(p.stat().st_mode & 0o777) if p.is_file() else "missing")'
```

Expect `Configuration exists: True` and `Permissions: 0o400`. If it is missing,
check that the intended Docker context, Compose file and `api-config` volume
subpath are in use. Keep existing credentials; do not rerun fresh setup or loosen
file permissions to bypass the error. Retrieving a token does not rotate it and
requires no image rebuild or restart of the running services.

The API configuration is owned by UID 10001 with mode 0400. Use that UID
for token display. These containers drop all capabilities, so UID 0 cannot
bypass another user's file permissions. Keep both the restrictive file mode
and the container capability restrictions in place.

## Everyday operation

Run these from the checkout. Stop containers without deleting data:

```bash
docker compose -f compose.local.yaml down
```

Start them again, without repeating credential generation or initialization:

```bash
docker compose -f compose.local.yaml up -d --wait --wait-timeout 240
```

Check status or force a report refresh:

```bash
docker compose -f compose.local.yaml ps
docker compose -f compose.local.yaml restart reports
```

Docker Desktop must be running. Processing pauses when the Mac sleeps or Docker
stops. The fixed project and volume names describe one installation per Docker
engine; a second checkout would share the same installation, not create another.

## Import Apple Health data (no iOS client required)

This is the normal data-entry workflow for the local Mac installation. You use
Apple's built-in Health app to export your data; the Health Data Hub iOS app is
not required. Repeat the export/import when you want to update your dashboard.

### Export from the iPhone and transfer to the Mac

1. Open **Health**, go to Summary (or Browse), and tap your profile picture or initials.
2. Choose **Export All Health Data** and wait for the export to finish.
3. Use AirDrop or another private transfer method to save the export on your Mac.
4. Keep the original ZIP, normally named `export.zip`. It contains `export.xml`
   and may include workout-route GPX files. Do not upload it to GitHub.

See [Apple's export instructions](https://support.apple.com/guide/iphone/iph5ede58c3d/ios).
The commands below assume the ZIP is at `$HOME/Downloads/export.zip`. Adjust
the path if your file has a different name or location.

### If you have only export.xml

The managed `healthhub-ingest` command accepts a ZIP, not a bare XML file. It
accepts `export.xml` at the ZIP root or inside `apple_health_export/`. Prefer the
original Apple ZIP to retain any associated route files.

If only `~/Downloads/export.xml` remains, package it without changing the XML:

```bash
test ! -e "$HOME/Downloads/healthhub-xml.zip" &&
zip -j "$HOME/Downloads/healthhub-xml.zip" "$HOME/Downloads/export.xml"
```

Use `healthhub-xml.zip` as the source path in the staging command below. This
XML-only archive cannot supply GPX routes that were not included. Do not use
`export_cda.xml` in place of `export.xml`.

### Copy the ZIP into Docker's import storage

The importer manages and may move its input file. Stage a copy in the Docker
volume so the original file on your Mac stays intact. This command mounts the
original read-only and sets the copy's ownership for the importer:

```bash
cd "$HOME/Projects/health-data-hub-local" &&
docker run --rm \
  --user 0:0 \
  --network none \
  --entrypoint sh \
  --mount type=volume,source=healthhub-local-data,target=/data \
  --mount "type=bind,source=$HOME/Downloads/export.zip,target=/source/export.zip,readonly" \
  healthhub-backend:local -c '
    set -eu
    install -d -o 10001 -g 10001 -m 0700 /data/imports/incoming
    if [ -e /data/imports/incoming/export.zip ]; then
      echo "Staged export.zip already exists; inspect it before staging another archive."
      exit 1
    fi
    install -o 10001 -g 10001 -m 0600 /source/export.zip /data/imports/incoming/export.zip
    echo "Export copied into import storage."
  '
```

If Docker reports that the bind source does not exist, check the Mac file path.
If Docker Desktop requests access to Downloads, grant access to the location
containing the export. Do not change the container's credential permissions.

### Import and refresh the dashboard

```bash
docker compose -f compose.local.yaml --profile tools run --rm importer \
  healthhub-ingest /imports/incoming/export.zip \
  --parse-routes --no-enrich-weather &&
docker compose -f compose.local.yaml restart reports
```

Keep Docker running and the Mac awake until the import completes; large exports
can take considerable time. A successful import prints an import ID, archive
location, log path and record counts. The original ZIP on the Mac is preserved;
the managed copy is retained under the volume's `imports/archive` directory.

Allow time for report generation, then reload http://localhost:18080. Check:

```bash
docker compose -f compose.local.yaml logs --tail 30 reports
docker compose -f compose.local.yaml ps
```

The dashboard shows running workouts within its reporting scope, not every type
of imported health record. An older export or one without running workouts may
still produce an empty running dashboard after a successful import. The report
normally fetches a six-month window and may select a more recent running block.

### Repeat imports and failures

- A new export can be staged and imported using the same procedure after the
  previous staged file has been consumed. Keep your original exports separately.
- An identical ZIP that already completed successfully is rejected with
  `This archive has already been successfully imported.` and exit code 2. This
  is expected duplicate protection; the chained refresh command will not run.
- An interrupted import may have committed some batches. Preserve the volume
  and logs, fix the cause, and retry from a fresh staged copy of the original.
  Retry rereads the archive rather than resuming at an XML byte position.
- Never reset the database or delete the volume to resolve an import failure.
  Review logs before sharing; they may contain sensitive paths or error details.

### Optional synthetic import check

To test before using personal data, substitute
`source=$PWD/examples/synthetic-apple-health-export.zip` for the bind source in
the staging command, retaining `target=/source/export.zip`. Then run the same
import command with weather disabled. The fixture contains three invented runs
dated December 2026; see [fixture details](examples/README.md).

Unlike the rolled-back startup smoke check, importing this fixture **persists
synthetic records**. Use a disposable installation if you do not want those
records mixed with personal data. Old fixture dates may fall outside the
dashboard's reporting window. These import instructions follow the existing
importer contract; an actual Mac import is still awaiting operator validation.

## Data and recovery

The external volume `healthhub-local-data` holds PostgreSQL, credentials,
reports, import storage and analytics state. It survives ordinary Compose
shutdowns and container recreation. It is not a backup: deleting this volume
or resetting Docker Desktop can destroy the installation.

Keep the volume and source checkout together in your recovery planning. A
database dump alone does not preserve the credentials and database roles needed
to restore this system. Off-device backup and restoration on another Mac remain
to be rehearsed before relying on this installation as the only data copy.

The Rocky host-path commands in OPERATIONS.md do not apply to this volume
layout; use the Mac import procedure above.

Weather is deliberately disabled, and the importer has only the internal
database network. Enabling weather requires both configuration and an explicit
networking change; changing a flag alone is insufficient.

## Pulling project updates on the Mac

Run Git as your normal Mac account, without sudo. A pull updates the checkout;
it does not update running containers or regenerate credentials.

### Preserve the original manually created Compose file

If you followed the initial interactive walkthrough, `compose.local.yaml` may
still be an untracked file. Git cannot pull the now-published file over it.
This one-time check preserves that file outside the checkout before pulling:

```bash
(
  set -e
  cd "$HOME/Projects/health-data-hub-local"
  if [ -f compose.local.yaml ] &&
     ! git ls-files --error-unmatch compose.local.yaml >/dev/null 2>&1; then
    backup_dir=$(mktemp -d "$HOME/Projects/healthhub-compose-backup.XXXXXX")
    mv compose.local.yaml "$backup_dir/"
    echo "Previous Compose file saved in $backup_dir"
  fi
)
```

The running containers and Docker data volume are unaffected. Compare the saved
file with the downloaded version before applying container changes, especially
if you customized the timezone, ports or service configuration.

### Routine pull

This block requires a clean checkout on `main` and permits only a fast-forward:

```bash
(
  set -e
  cd "$HOME/Projects/health-data-hub-local"
  if [ "$(git branch --show-current)" != main ]; then
    echo "Stopped: expected the main branch."
    exit 1
  fi
  if [ -n "$(git status --porcelain)" ]; then
    echo "Stopped: preserve and reconcile local changes before pulling."
    git status --short
    exit 1
  fi
  git pull --ff-only origin main
  git log -1 --oneline
)
```

If Git reports local changes, untracked files or diverging branches, stop and
review them. Preserve customized configuration before reconciling it. Do not
use `git reset --hard`, `git clean`, forced pulls or blind overwrites as an
update procedure. A failed pull does not require resetting Docker or its volume.

### Decide whether deployment is needed

| Changed files | Next action |
| --- | --- |
| Documentation only | The pull is sufficient. |
| `show_token.py` | The pull is sufficient for the documented bind-mounted token command; no rebuild or restart. |
| `configure_local.py` | Review the change. Do not rerun fresh setup on an existing volume. |
| `analytics/` | Rebuild the analytics image and recreate reports and webhook containers, as below. |
| Backend, database schema, dependencies or Compose configuration | Review compatibility and the release-specific migration/rollback requirements before deployment. A generic pull is not a supported database upgrade. |

For a compatible analytics-only change, after a successful pull:

```bash
cd "$HOME/Projects/health-data-hub-local" &&
docker build -t healthhub-analytics:local ./analytics &&
docker compose -f compose.local.yaml up -d --no-deps --force-recreate \
  --wait --wait-timeout 240 reports webhook &&
docker compose -f compose.local.yaml ps
```

The reports scheduler generates a new page on startup. Allow it to finish, then
reload http://localhost:18080. Inspect `docker compose -f compose.local.yaml
logs --tail 30 reports` if generation fails. Restarting a container alone does
not incorporate changed source files into its image.

Keep your existing `healthhub-local-data` volume and credentials throughout.
The commands above do not run `configure_local.py` or database initialization.
Back up before changes affecting stored data; a rehearsed full Mac recovery and
general schema-upgrade procedure are still outside this preview's validation.

## Delete one workout

To permanently remove an unwanted workout from the local database, run this
helper on the Mac (Python 3 and Docker Desktop must be available):

```bash
cd "$HOME/Projects/health-data-hub-local" &&
python3 delete_workout.py
```

Enter the database workout ID when prompted, then type `DELETE` followed by
that ID to confirm (for example, `DELETE 1285`). Any other confirmation cancels.
Use the database workout ID, not a HealthKit UUID. The helper uses
`compose.local.yaml` beside the script and the current Docker context; check
`docker context show` if you operate more than one Docker installation.

This deletes only the selected workout and its associated statistics, events,
activities, route points, routes and weather. It does not remove the original
Apple Health export or the workout from Apple Health. A later import or sync
may recreate it. Back up before deletion if you need to recover the record.

The helper validates the ID and locks the workout, then deletes related rows
before the workout because the database uses foreign keys without cascading
deletion. All deletions run in one transaction: a SQL error rolls back the
transaction. An unknown ID fails without deleting anything. It prints only
the ID and row counts, not raw health records or credentials.

After successful deletion, regenerate the dashboard:

```bash
docker compose -f compose.local.yaml restart reports
```

Allow generation to finish, then refresh http://localhost:18080. If needed,
inspect `docker compose -f compose.local.yaml logs --tail 30 reports`.
Updating `delete_workout.py` requires only pulling the repository changes;
no image rebuild is needed.

## Troubleshooting and boundaries

If startup fails, inspect status and the relevant service logs:

```bash
docker compose -f compose.local.yaml ps -a
docker compose -f compose.local.yaml logs --tail 50 db api reports webhook dashboard
```

Review logs before sharing; do not print secret JSON files or tokens. A missing
volume/subpath means setup did not finish or the wrong Docker context is in use.
A port-in-use error means another process occupies 18000 or 18080; stop and
resolve the conflict instead of exposing ports on all network interfaces.

The API and dashboard bind to `127.0.0.1`; PostgreSQL and the webhook have no
published ports. This is a local preview without public dashboard authentication.
Phone synchronization requires a separately configured, reachable HTTPS endpoint;
the iPhone's localhost is not the Mac. No automatic upgrade procedure is supplied.

## Deploy the Fastest 10K update on an existing Mac installation

This specific update adds an optional API result without a database migration.
After pulling the repository using the routine update procedure above, run:

```bash
cd "$HOME/Projects/health-data-hub-local" &&
docker build -t healthhub-backend:local ./backend &&
docker build -t healthhub-analytics:local ./analytics &&
docker compose -f compose.local.yaml up -d --no-deps --force-recreate \
  --wait --wait-timeout 240 api &&
docker compose -f compose.local.yaml up -d --no-deps --force-recreate \
  --wait --wait-timeout 240 reports webhook &&
docker compose -f compose.local.yaml ps
```

Keep the existing data volume and credentials; do not rerun initialization.
Refresh the dashboard after report generation. Each 5K/10K card is hidden if
there is no valid timing in the report period, even when a workout's total
distance is long enough. No reimport is needed if matching distance samples
are already stored. The API must be updated before 10K timing can appear.
