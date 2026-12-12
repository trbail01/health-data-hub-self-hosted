# Distribution preparation — December 11, 2026

This record documents verification before the initial source publication.
The owner approved a separate public distribution repository and selected MIT
for the application code. Image publication and a downloadable prerelease remain
separate steps. The private development repositories were not changed.

## Prepared

- Independent source subset from the existing explicit release allowlist.
- MIT notices in the repository and both image build contexts.
- Exact Python runtime versions from a working test deployment; pinned Python,
  PostgreSQL and Nginx image references; pinned backend build dependencies.
- Fresh Rocky Linux installer supporting source builds and digest-locked images.
- Source and image-only ZIP packaging with generated checksum manifests.
- Manual GitHub Actions workflow for two image builds and review artifacts.
- Installation, synthetic-data, operating and publishing walkthroughs.

## Verified locally and on the first test VM

- Release tests cover source checksums, existing-output protection, path traversal,
  mutable image rejection, image/source separation, lock mismatch, architecture
  checks and refusal to format used disks.
- Distribution checks cover the 91-file package boundary, common disclosure
  patterns, the MIT notice and the known synthetic fixture hash.
- Both review images built successfully on Linux amd64, using separate image tags.
- Both images passed `pip check` and application-module import checks.
- Installed Python distributions retained identifiable license/notice files.
- The running test application remained on its original images; all five services
  were healthy afterward. The rolled-back second VM was left untouched.

## Not yet verified or completed

- The GitHub Actions workflow has not run on GitHub.
- Public GHCR image visibility and anonymous pulls have not been tested.
- Digest-pull installation has not been accepted on a fresh Rocky VM. The earlier
  source installer test does not substitute for that acceptance test.
- Third-party inventory review is not a completed legal assessment; preserve
  notices and address redistribution obligations before public image publication.
- Fresh-server recovery, automated upgrades and public HTTPS remain future work.

The approved source destination is `trbail01/health-data-hub-self-hosted`.
Publishing this reviewed subset makes its application source, documentation and
synthetic example public; it does not expose either private development
repository or its Git history. See MAINTAINERS.md for the remaining image and
prerelease publication steps.
