# Third-party components

The MIT license at the repository root applies to the Health Data Hub application
code and distribution tooling, not to third-party software bundled in images.

Runtime package versions are recorded in `backend/requirements.lock` and
`analytics/requirements.lock`. The dependency distributions include their own
license metadata and, where provided by the package, license files. Base images
retain their operating-system package notices. PostgreSQL, Nginx and Python retain
their respective upstream licenses; none are relicensed by this repository.

Before the first public image release, review the actual built-image dependency
and OS package inventories and their notices. Include any additional notices or
source-offer material those licenses require. This document is an inventory guide,
not a completed legal review. No third-party notice files should be removed to
reduce image size.

The locally built review images were inspected on December 11, 2026. Each
installed Python distribution had at least one identifiable license/notice file.
Notable metadata included LGPL-3.0-only for psycopg, psycopg-binary and
psycopg-pool; MPL-2.0 for certifi; Apache-2.0 for Requests and OpenTelemetry API;
and MIT/BSD/PSF licenses for other runtime dependencies. These remain upstream
licenses even though the application is MIT licensed. The workflow exports
inventories for the exact images it builds; review those before publication.

The application contains preserved AI-assisted project code. An external
Apple Health CSV parser was used historically as a comparison reference; the
project history records that it was not copied directly. This statement does not
replace review of any future contributed third-party code.
