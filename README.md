# Health Data Hub — self-hosted preview

Run the Health Data Hub API, PostgreSQL database and running analytics dashboard
on one Rocky Linux 9 x86_64 server. Import an Apple Health export, or connect the
separately distributed iOS client. The iOS application is not included here.

For an Intel Mac with Docker Desktop, use the [local Mac walkthrough](MAC-LOCAL.md).
It uses persistent Docker volumes and direct localhost access; no Rocky installer
or SSH tunnel is needed. Initial startup and dashboard access have been validated.
Mac users can [import an Apple Health export](MAC-LOCAL.md#import-apple-health-data-no-ios-client-required)
without the Health Data Hub iOS app. The guide covers the original export ZIP,
packaging a standalone `export.xml`, staging, importing and refreshing reports.

**Rocky preview scope:** SSH-tunnel access only. Application ports stay on server
loopback. Public HTTPS and dashboard authentication are not implemented in this
distribution. This is a personal-data system, not a multi-user hosted service.

## Install a published release

Once a version is published, download its custom `health-hub-install.zip` and
`SHA256SUMS` attachments from this repository's Releases page. Do not substitute
GitHub's automatically generated source archive. No private-repository account
or registry login should be required for a public installation release.

On a fresh Rocky Linux 9 server with sudo and an approved blank data disk or
mounted empty data filesystem:

```sh
sudo dnf -y install python3
# Upload the two release attachments into your home directory first.
sha256sum --check --ignore-missing SHA256SUMS
sudo install -d -m 0755 /opt/healthhub-test
sudo python3 -m zipfile -e health-hub-install.zip /opt/healthhub-test
cd /opt/healthhub-test
sudo python3 install_rocky.py --check
sudo python3 install_rocky.py
```

Compare the release checksum through a trusted source and stop on any mismatch.
The wizard asks for storage, timezone and explicit disk-formatting confirmation.
It installs Docker, generates credentials, initializes the database and waits for
health checks. For image releases it pulls digest-locked images; source releases
build the images locally. The installer refuses to adopt an existing Docker host.

See [the complete Rocky walkthrough](FRESH-ROCKY.md) for prerequisites, transfer,
snapshot retesting and failure recovery. Releases initially target **linux/amd64**.

## Open the dashboard

On your own computer, keep this SSH tunnel running:

```sh
ssh -N -L 28080:127.0.0.1:18080 -L 28000:127.0.0.1:18000 USER@SERVER
```

Visit `http://localhost:28080/`; API health is `http://localhost:28000/health`.
The initial dashboard is empty. Use the included [synthetic example](examples/README.md)
to validate your installation before importing personal exports.

## Operations and limits

After installation, run `sudo python3 show_token.py read` or
`sudo python3 show_token.py sync` from the release directory in a private
terminal. See [API tokens and phone setup](OPERATIONS.md#api-tokens-and-phone-setup)
before using them with a client.

- [Status, import, backup, recovery and upgrade guidance](OPERATIONS.md)
- [MIT application license](LICENSE)
- [Third-party software and notices](THIRD-PARTY.md)
- [Maintainer publishing walkthrough](MAINTAINERS.md)

Data persists outside containers under the chosen mount. Credentials are generated
per installation and stored in protected files on the host. The release contains
no existing health database, personal export, API credentials or private Git history.

## Dashboard and weather preferences

The dashboard supports automatic seasonal colors, special holiday illustrations,
a manual theme selector and an option to disable holiday accents. It follows the
viewer's local date using Northern Hemisphere seasons and U.S. holidays. All
artwork and controls are embedded in the generated page with no external requests.
See [dashboard themes and calendar](DASHBOARD-THEMES.md). These source changes
take effect after an updated analytics image is deployed and the report regenerated;
an existing pinned-image installation does not update itself.
The **Get Health Data Hub on GitHub** link at the bottom of both dashboard views
directs visitors to this repository for installation instructions and releases.

Starting with v0.2.0-alpha.1, setup asks for a dashboard title and whether to
look up weather after Apple Health ZIP imports. Press Enter for **Running Stats**
and no external weather requests. The title appears in the browser tab and
page heading, including before the first import.

Opting in allows the importer to send workout coordinates, dates and times to
Open-Meteo. Use the [import instructions](OPERATIONS.md#imports) to apply the
saved choice or skip weather for a specific archive. This is a fresh-install
release. Do not rerun setup over an existing deployment.

The source deployment was validated on Rocky Linux 9.9 with service health,
authentication/SQL checks, credential-preserving resume and automatic reboot
recovery. The digest-pull distribution needs its own clean-host acceptance test
after image publication. Off-server recovery, automated upgrades and a public
HTTPS deployment are not claimed as completed features.

## Build from this repository

No private repositories are required. After cloning this repository, build an
allowlisted source bundle using Python 3.9+:

```sh
python3 -m unittest discover -s tests -v
python3 tools/check_distribution.py
python3 tools/build_release.py --output dist/health-hub-source.zip
```

Transfer and extract that custom ZIP into a fresh application directory before
running the installer. Do not run the installer directly in a Git checkout: the
packager supplies the checksum manifest used by setup and resume.
