# Publishing walkthrough

This public distribution contains a reviewed source subset and no private
development Git history. For subsequent releases, skip repository creation.

Repository: `trbail01/health-data-hub-self-hosted`.
Candidate version: `0.2.0-alpha.1`. Scope: Rocky Linux 9 x86_64, SSH access only.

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

- `ghcr.io/trbail01/health-data-hub-backend:0.2.0-alpha.1`
- `ghcr.io/trbail01/health-hub-analytics:0.2.0-alpha.1`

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
tagged `v0.2.0-alpha.1`. Mark it as a prerelease. Attach `health-hub-install.zip`,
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
