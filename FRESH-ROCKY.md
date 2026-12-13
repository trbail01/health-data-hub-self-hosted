# Fresh Rocky Linux 9 installation

This installer deploys the private **test** profile on one server: PostgreSQL,
FastAPI, scheduled analytics, webhook receiver and dashboard. The native iOS app
remains separate. Public HTTPS and dashboard authentication are not included yet.

## Prepare beforehand

- A fresh Rocky Linux 9 VM, an SSH account with sudo, and a trusted SSH host key.
- SELinux enforcing and firewalld active. Do not disable either for installation.
- A mounted data filesystem or a blank dedicated data disk you authorize the
  installer to partition and format. The OS disk is not a data-disk candidate.
- An IANA timezone, such as `America/Chicago` or `UTC`.
- Outbound access to Rocky package mirrors, `download.docker.com`, container
  registries and Python package downloads. The source bundle builds images here; the prebuilt-image bundle pulls public digest-locked images instead.
- Sufficient OS-disk space for Docker images/builds and data-disk space for your
  imports/database. The test VM has about 8 GB RAM, a 32 GB OS disk and a
  100 GB data disk; this is a test example, not a production sizing guarantee.
- An off-server backup plan. Local backup directories alone cannot survive disk
  loss. Do not copy another installation's credentials or personal data.

No API/dashboard DNS names or certificates are needed for SSH-tunnel access.
Only SSH needs to be reachable. Application ports stay on server loopback;
PostgreSQL and the webhook have no host-published ports.

## Get the release onto the VM

The maintainer builds the allowlisted bundle with `tools/build_release.py`. Use the published custom installer attachment when available.
Transfer that ZIP using SCP/SFTP. Compare its SHA-256 checksum with the value
provided by the maintainer over a trusted channel. The included manifest detects
changed payload files; it is not a publisher signature.

On your Windows computer, open PowerShell in the folder containing the ZIP.
Replace the example filename, SSH key path, account and server address as needed:

```powershell
Get-FileHash .\health-hub-test.zip -Algorithm SHA256
scp -i "$env:USERPROFILE/.ssh/id_rsa" .\health-hub-test.zip USER@SERVER:health-hub-test.zip
ssh -i "$env:USERPROFILE/.ssh/id_rsa" USER@SERVER
```

The final command opens a shell on the server. Run the following commands there,
comparing `sha256sum` with the Windows hash before extracting:

```sh
sudo dnf -y install python3
sha256sum ~/health-hub-test.zip
sudo install -d -m 0755 /opt/healthhub-test
sudo python3 -m zipfile -e ~/health-hub-test.zip /opt/healthhub-test
cd /opt/healthhub-test
sudo python3 install_rocky.py --check
sudo python3 install_rocky.py
```

Extract only the trusted release into a new, empty directory. Do not overlay an
existing installation. The installer is designed to run from that extracted
release, not directly from the backend repository checkout.

## Retesting after a VM snapshot rollback

For a full fresh-install test, restore the state from before Docker installation
and data-disk formatting. Make sure the rollback includes **both the OS disk and
the data disk**; an excluded data disk can retain the previous database and
credentials even when the OS is rolled back.

Before starting, inspect the server:

```sh
lsblk -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINTS
command -v docker
sudo test ! -e /opt/healthhub-test && echo "Application directory is absent"
```

For the blank-disk path, the selected data disk should have no partitions,
filesystem or mounts. `command -v docker` should return no executable. If these
checks differ, stop and inspect the snapshot state; do not erase disks or delete
credentials merely to make the installer run. The installer deliberately refuses
existing disk contents and existing Docker installations.

Upload and extract the bundle again after rollback. A fresh run generates new
credentials; old test API tokens will no longer apply. Restart the workstation
SSH tunnel if the rollback disconnects it. If SSH reports a changed host key,
verify the VM's fingerprint through its console before updating known hosts.

## Run the wizard

The wizard asks for the data mount, timezone, and (only if no data mount exists)
the blank disk. It also asks for a dashboard title and permission to look up
weather after ZIP imports. Formatting requires typing `ERASE /dev/your-disk`. It refuses
disks with existing signatures, partitions, mounts, dependent devices or a
read-only flag. A final summary precedes installation.

Use up to 100 printable characters for the title. Press Enter to use
`Running Stats`. Weather is off by default. Choosing yes gives the importer
outbound network access and sends coordinates, dates and times for eligible
workouts to Open-Meteo. The API sync service does not perform these lookups.

For scripted setup, use `--dashboard-title "My Running Journal"` and either
`--weather` or `--no-weather`. With `--yes` alone these two preferences use
their defaults. Resume preserves both choices from the original installation.

The installer then:

1. Checks Rocky/SELinux/firewalld and verifies source checksums.
2. Installs host prerequisites, then prepares the approved data filesystem.
3. Installs Docker Engine and Compose from the official RHEL package repository,
   checking the documented repository signing-key fingerprint.
4. Makes Docker startup depend on the data mount and enables SELinux integration.
5. Generates separate protected credentials and initializes the database roles/schema.
6. Builds source images or pulls locked published images, starts services, waits for health checks, and tests authentication,
   SQL permissions and synthetic sync/deduplication in a rolled-back transaction.

Docker installation follows the [official repository instructions](https://docs.docker.com/engine/install/rhel/).
The application/database live on the data disk; Docker images and build cache
remain on the OS disk. The script never grants the SSH user Docker group access.

## Access and first import

On your workstation, keep this command running, replacing USER and SERVER:

```sh
ssh -N -L 28080:127.0.0.1:18080 -L 28000:127.0.0.1:18000 USER@SERVER
```

Open `http://localhost:28080/` and `http://localhost:28000/health`.
The workstation ports differ from the first test deployment so both tunnels can
coexist. Data endpoints require the generated API token; credentials are not
printed by setup. The final screen lists the [commands to retrieve each
token](OPERATIONS.md#api-tokens-and-phone-setup) later in a private terminal.
Start with a synthetic export before personal health data.
See [OPERATIONS](OPERATIONS.md) and [the synthetic example](examples/README.md) for import and operating commands.

## Failed or repeated setup

The release directory holds a root-only `installer-state.json` containing stage
names, selected paths, filesystem UUID and source-manifest hash, but no secrets.
Once you have resolved a failure, continue with:

```sh
cd /opt/healthhub-test
sudo python3 install_rocky.py --resume
```

Resume checks that the release and mounted filesystem match. Completed setup
stages are skipped; credentials are preserved. Services are brought up and smoke
checks are repeated. This is not an upgrade command. Incomplete disk creation or
partial credential creation stops for manual review rather than reformatting or
regenerating secrets. Never delete the data directory to force a rerun.

After setup, validate synthetic import, duplicate rejection, reboot persistence
and backup recovery. The earlier December 8 restore reused the original cluster's
roles; recovery onto an independently initialized server remains a separate test.

## Release limits

Application runtime versions and base-image references are pinned. Published image bundles lock application images by digest. Docker host packages still follow the configured official repository; builds are not claimed to be bit-for-bit reproducible. Public HTTPS,
dashboard authorization, controlled upgrades, scheduled off-server backups and
fresh-server disaster recovery need separate completion before a public deployment.
