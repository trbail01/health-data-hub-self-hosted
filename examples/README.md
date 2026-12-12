# Synthetic Apple Health example

`synthetic-apple-health-export.zip` contains entirely invented data:

- 3 running workouts, totaling 135 minutes and 22.5 km
- 9 health records (heart rate, steps and VO2 max)
- 3 activity summaries
- 1 fictional route at the equator, containing 3 points

Dates: December 1, 3 and 5, 2026. No person's health records or recorded route
locations are included. Keep weather enrichment disabled when importing this.

On the test server, using the default data mount and release location:

```sh
cd /opt/healthhub-test
sudo install -d -o 10001 -g 10001 -m 0700 /srv/health-data-hub/imports/incoming
sudo install -o 10001 -g 10001 -m 0600 examples/synthetic-apple-health-export.zip /srv/health-data-hub/imports/incoming/synthetic-apple-health-export.zip
sudo docker compose -f compose.test.yaml --profile tools run --rm importer healthhub-ingest /imports/incoming/synthetic-apple-health-export.zip --parse-routes --no-enrich-weather
sudo docker compose -f compose.test.yaml restart reports
```

Substitute your selected data mount if different. The incoming ZIP is managed by
the importer and may be moved after success. Wait for the refreshed dashboard.

To test identical-archive rejection, repeat the `install` and import commands.
The importer should report the archive was already successfully imported and
exit with code 2; counts should remain unchanged. This does not test a different
archive containing overlapping records or performance at personal-export scale.
