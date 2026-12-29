# Maintainer release guide

This public distribution contains a reviewed source subset and no private
development Git history. For an existing repository, use the repeatable procedure
below. The detailed sections afterward cover first-time setup and release testing.

Repository: `trbail01/health-data-hub-self-hosted`.
The [VERSION](VERSION) file is authoritative; never copy an old version number
from release notes. Scope: Rocky Linux 9 x86_64, SSH-tunnel access only.

## Publish a new version: repeatable checklist

Pushing Git commits does **not** publish new images or installers. The manual
workflow publishes container images and prepares files for review; the final
GitHub Release is a separate step. Existing installations are not upgraded by
publishing a release.

1. **Prepare the source.** Bring over reviewed backend/analytics changes, keeping
   the public distribution boundary and licenses intact. Check the working tree
   and branch before pulling. Resolve local changes rather than resetting them.
   Do not recreate the repository for each release.

   In PowerShell, from the self-hosted repository:

   ```powershell
   git status --short
   git branch --show-current
   git pull --ff-only origin main
   Get-Content VERSION
   ```

2. **Choose a new, unused version.** Check existing GitHub release tags and both
   GHCR image tags. For example, after `0.2.0-alpha.2`, the next candidate might
   be `0.2.0-alpha.3`; this is an example, not a number to reuse. Set the variable
   below to the version you selected. Review the distribution and dependencies,
   then run the checks. Stop if a check fails.

   ```powershell
   $releaseVersion = '0.2.0-alpha.3' # Replace with your next unused version.
   Set-Content -Path VERSION -Value $releaseVersion -Encoding ascii
   python -m unittest discover -s tests -v
   if ($LASTEXITCODE -ne 0) { throw 'Tests failed' }
   python tools/check_distribution.py
   if ($LASTEXITCODE -ne 0) { throw 'Distribution checks failed' }
   git diff --check
   if ($LASTEXITCODE -ne 0) { throw 'Diff checks failed' }
   git diff -- VERSION
   git add VERSION
   git commit -m "Prepare $releaseVersion release"
   if ($LASTEXITCODE -ne 0) { throw 'Commit failed' }
   git push origin main
   if ($LASTEXITCODE -ne 0) { throw 'Push failed' }
   git rev-parse HEAD
   ```

   Record the commit SHA. Other reviewed changes should already be committed.

3. **Run the build.** Open [Actions](https://github.com/trbail01/health-data-hub-self-hosted/actions),
   select **Prepare versioned images and installer**, and run it on `main`.
   Approve the `distribution-release` environment if reviewers are configured.
   Check that the run's commit is the intended release commit. The workflow builds
   `linux/amd64` images, checks imports/dependencies, pushes both images, and
   creates installer/source ZIPs. It does not publish a GitHub Release.

   If either image was pushed before a failure, increment VERSION before another
   build attempt. Do not overwrite an existing image tag. Investigate registry
   errors rather than treating them as evidence a version is unused.

4. **Download the artifact.** From the successful run, download **release-review**
   and extract it. Upload its nine files listed below, not the outer artifact ZIP.
   Keep all files from the same workflow run; do not mix checksums or image
   references from different builds. Artifact retention is currently 30 days.

5. **Review and test.** Review package inventories/licenses and ensure both image
   packages are public. Verify anonymous digest pulls and a fresh Rocky install
   using this run's `health-hub-install.zip` (see sections 5 and 6 below).
   Compare ZIP hashes with `SHA256SUMS`; on PowerShell use
   `Get-FileHash .\health-hub-install.zip -Algorithm SHA256`. On Linux, with both
   ZIPs and the checksum file together, use `sha256sum --check SHA256SUMS`.
   Record checks actually completed, along with any failures or untested areas.

6. **Draft the release.** Open [Releases](https://github.com/trbail01/health-data-hub-self-hosted/releases)
   and draft a new release. Create tag `v<VERSION>` pointing at the exact commit
   used by the successful build, even if `main` has moved since then. If using a
   pre-existing tag, confirm it points to that same commit. Use title
   `Health Data Hub Self-Hosted <VERSION>` and mark an alpha as a **prerelease**.
   Attach all nine generated files and fill in the description template below.

7. **Publish after acceptance checks pass.** Verify the uploaded filenames and
   ZIP hashes against the tested artifact. Publish the draft, then check the
   downloads and anonymous image pulls while signed out. Keep the reviewed
   workflow URL and commit SHA in the release notes. Tell users to download
   **health-hub-install.zip**, not GitHub's automatic source archives.

## Exactly which files to attach

Attach **all nine files** extracted from `release-review`:

| File | Purpose |
| --- | --- |
| `health-hub-install.zip` | Fresh-server installer pinned to the published image digests; the normal user download |
| `health-hub-source.zip` | Reviewed, allowlisted source bundle with its generated manifest; can build images locally |
| `SHA256SUMS` | Checksums for the two custom ZIPs |
| `backend-image.txt` | Exact backend image reference including SHA-256 digest |
| `analytics-image.txt` | Exact analytics image reference including SHA-256 digest |
| `backend-python-inventory.json` | Backend Python dependency inventory |
| `analytics-python-inventory.json` | Analytics Python dependency inventory |
| `backend-os-packages.txt` | Backend operating-system package inventory |
| `analytics-os-packages.txt` | Analytics operating-system package inventory |

GitHub automatically adds **Source code (zip)** and **Source code (tar.gz)**.
Leave those alone; do not upload them yourself. Seeing eleven assets total is
normal: nine custom attachments plus two automatic archives. The automatic
archives do not contain the generated installer manifest/image lock and are not
substitutes for the custom installer or source bundle. Users installing the
prebuilt release normally need only `health-hub-install.zip` and `SHA256SUMS`;
the other attachments support source access, review and reproducibility.

## Reusable prerelease description

Replace every bracketed placeholder and remove instructions before publishing.
Describe changes since the previous release, not a fixed historical feature list.
For the themes/10K release, relevant changes include seasonal/holiday themes,
independent appearance controls, Matrix, conditional 5K/10K cards, missing-distance
handling, the local Mac deletion helper, and improved operator documentation.

```markdown
## What's new
- [User-visible change and its behavior]
- [Other changes since the previous release]

## Install
Download **health-hub-install.zip** and **SHA256SUMS** from this release.
Verify the checksum and follow [the Rocky installation guide](https://github.com/trbail01/health-data-hub-self-hosted/blob/v<VERSION>/FRESH-ROCKY.md).
The installer pulls application images pinned to exact SHA-256 digests.
Do not substitute GitHub's automatically generated Source code archives.

## Validation performed
- [Fresh Rocky version/architecture and checks actually completed]
- [Synthetic import, duplicate rejection, dashboard and reboot checks completed]
- [Known failures, skipped checks or untested areas]

## Preview limitations
- Alpha prerelease intended for testing; Rocky deployment targets linux/amd64.
- Dashboard/API access uses an SSH tunnel. Public HTTPS and dashboard
  authentication are not included in this distribution.
- The fresh-install wizard is not an upgrade tool. Existing installations must
  follow deployment-specific update instructions and preserve data/credentials.
- [Release-specific limitations and recovery/migration considerations]

Start with synthetic data before importing personal health records.

## Build provenance
- Source commit: [exact workflow commit SHA]
- Build: [successful Actions run URL]
- Backend image: [complete reference from backend-image.txt]
- Analytics image: [complete reference from analytics-image.txt]
```

For the 10K feature, include that timing covers workout start to the first 5 or
10 km with stops included, estimated from matching distance samples. Cards hide
when timing is unavailable; current iOS-only sync does not supply these samples.
Do not claim fresh-install or recovery testing merely because unit tests passed.

## 1. Review the clean folder

Review `LICENSE`, `THIRD-PARTY.md`, `distribution-files.json`, the README, and
both container build contexts. The MIT notice covers the application's code;
keep upstream notices. Inspect the built images' Python and operating-system
inventories before making them public. Review the synthetic ZIP separately.

The private development repositories remain unchanged and private. This new
repository contains application source, so recipients can inspect that source.
Do not make a private development repository public as a shortcut.

Run locally:

```sh
python -m unittest discover -s tests -v
python tools/check_distribution.py
python tools/build_release.py --output dist/health-hub-source.zip
```

The package builder fails if the output already exists. Choose a new filename
for another build; keep old validated artifacts available for comparison.

## 2. Create the separate GitHub repository

After reviewing and approving public distribution, authenticate GitHub CLI as
your normal user and create the repository. Do not run GitHub CLI with sudo.

```sh
gh auth login
git init -b main
git add .
git diff --cached --stat
git commit -m "Initial MIT-licensed self-hosted preview"
gh repo create trbail01/health-data-hub-self-hosted --public --source=. --remote=origin
git push -u origin main
```

Run these from this folder only. If it is already initialized, skip `git init`;
if a remote/repository already exists, inspect it instead of recreating it.
Review `git diff --cached` as well as the summary before committing. Build output,
configuration and secret files are excluded by `.gitignore`.

## 3. Configure release approval

In GitHub, open Settings → Environments and create `distribution-release`.
Add required reviewers and restrict deployment branches to `main` where your
repository/account supports these controls. The workflow uses that environment;
without required-reviewer configuration, its name alone does not enforce review.

Only run the manual workflow after reviewing the source and license inventories.
The workflow uses the repository's `GITHUB_TOKEN` with package write access;
it requires no token that can read either private development repository.

## 4. Build the first version

Open Actions → **Prepare versioned images and installer** → Run workflow on main.
Approve its environment request if configured. It builds amd64 images from this
repository, checks dependencies and imports, and pushes:

- `ghcr.io/trbail01/health-data-hub-backend:<VERSION>`
- `ghcr.io/trbail01/health-hub-analytics:<VERSION>`

It then builds an installer ZIP referencing the resulting SHA-256 image digests.
The workflow produces the `release-review` artifact with the installer ZIP,
source ZIP, checksums, image references and package inventories. It does **not**
publish a GitHub Release automatically. Version reuse is rejected if a tag is
visible in the registry; always increment VERSION for another release attempt
after either image has been pushed. Registry/network errors need investigation.

Review both package inventories and included upstream licenses. Package metadata
is evidence for review, not a substitute for checking redistribution obligations.

## 5. Make the two image packages publicly downloadable

In your GitHub profile's Packages section, open each new package's settings.
Verify its linked source is this distribution repository and change visibility
to public after review. A public repository does not by itself guarantee that
an independently permissioned package is publicly downloadable.

Test anonymous pulls from a disposable Linux machine without a GitHub login,
using the exact references in `backend-image.txt` and `analytics-image.txt`:

```sh
anonymous_config=$(mktemp -d)
DOCKER_CONFIG="$anonymous_config" docker pull ghcr.io/OWNER/IMAGE@sha256:ACTUAL_DIGEST
```

Substitute actual references, and test both images. No credentials should be
needed. Do not publish an installation release until both pulls work.

## 6. Test the installer artifact

Download the `release-review` artifact from Actions and extract it locally.
Inside it, find `health-hub-install.zip` and `SHA256SUMS`. Transfer those to a fresh
Rocky VM and follow the README. Do not test by overwriting the earlier source
installation. Snapshot rollback must include both OS and data disks.

Test both defaults and a custom title with weather enabled on separate fresh
installs. Check the heading and browser tab before and after import. Keep the
synthetic example offline. For online testing use an authorized routed export
and check the weather summary after import without a weather flag.

Verify fresh startup, synthetic import and identical-archive rejection,
credential-preserving resume, and automatic reboot recovery. Confirm setup pulls
the locked images without building them or authenticating to GitHub. This is the
acceptance test still required after publication; packaging tests cannot prove it.

## 7. Publish the prerelease

Once accepted, create a draft GitHub Release targeting the exact reviewed commit,
tagged `v<VERSION>`. Mark it as a prerelease. Attach `health-hub-install.zip`,
`health-hub-source.zip`, `SHA256SUMS`, both image-reference files and the reviewed
package inventories. Review release notes, then publish the draft.

The notes should state supported OS/architecture, SSH-only access, successful
checks, known recovery/upgrade limitations and the two immutable image digests.
Visitors download the custom installer ZIP; GitHub's auto-generated source ZIP
does not contain the generated installer manifest.

After publishing, test the README once while signed out of GitHub. Users should
need no access to your private repositories and no registry credentials.

## Later releases

Bring over only reviewed application changes from the private repositories;
never merge their history into this repository. Recheck the distribution
allowlist and dependencies, increment VERSION, validate images and repeat the
release process. Updating the source subset is a maintainer action, not something
performed on an end user's server. Keep upgrade/migration support separate from
fresh installation until a reviewed procedure exists.

References: [GHCR access and visibility](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry),
[publishing images from Actions](https://docs.github.com/en/actions/tutorials/publish-packages/publish-docker-images),
[GitHub releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases).
