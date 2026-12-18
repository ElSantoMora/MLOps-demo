# Demo runs: scenario set 2026-12-14

Scenario runs executed on December 17, 2026 in the permanent account `poc-airlines` (158711196925, `us-east-1`), job `mlops-demo-etl`, bucket `mlops-demo-158711196925-us-east-1`. Use this page to open each run's **Data quality** tab and the matching incident JSON during the rehearsal or as a backup in the demo.

## Summary

| Scenario | What was injected | Data Quality | Model | Incident |
| --- | --- | --- | --- | --- |
| S0 | Normal day | All 7 rules Passed | ran, no finding | No incident (expected) |
| S1 | Incomplete batch | `DetectAnomalies "RowCount"` Failed (3,500 vs lower bound 8,525) | ran, no finding | medium |
| S2 | Missing `flight_id` | `booking_flight_id_complete` Failed | ran, no finding | high + quarantine |
| S3 | Prices in another currency | Price rule Failed | ran, no finding | high + quarantine |
| S4 | Seats-unavailable spike JFK-LAX | All 7 rules Passed | booking, 13:00-16:00, JFK-LAX | medium |
| S5 | Searches with no results | All 7 rules Passed | booking, 09:00-11:00, zero_rate | medium |
| S6 | Check-in: document validation fails (MEX) | All 7 rules Passed | checkin, 10:00-13:00, DOC_VALIDATION, 91 passengers / 7 flights | medium |
| S7 | Check-in: app issues no boarding pass | All 7 rules Passed | checkin, 15:00-18:00, BOARDING_PASS_NOT_ISSUED, app, 127 passengers / 13 flights | medium |
| S8 | Boarding pass without check-in | `checkin_bp_has_checkin` Failed | ran, no finding | high + quarantine |

## Run IDs and links

Open the **Glue run** link and select the **Data quality** tab. The `results/` file holds the full run summary, including the model section (`"model"`), which does not appear in the Data quality tab.

| Scenario | Glue job run ID | Data quality result ID | Glue run | Run summary | Incident JSON |
| --- | --- | --- | --- | --- | --- |
| S0 | `jr_3f9319540754afaf75b192136b7f539fa183ec56499c2fcacfe7a666951366b4` | `dqresult-f7d7f53b1b39b4943a76df9d1c7c02f76578bda6` | [open](https://us-east-1.console.aws.amazon.com/gluestudio/home?region=us-east-1#/job/mlops-demo-etl/run/jr_3f9319540754afaf75b192136b7f539fa183ec56499c2fcacfe7a666951366b4) | [results/…951366b4.json](https://us-east-1.console.aws.amazon.com/s3/object/mlops-demo-158711196925-us-east-1?region=us-east-1&prefix=results/jr_3f9319540754afaf75b192136b7f539fa183ec56499c2fcacfe7a666951366b4.json) | — (none, as expected) |
| S1 | `jr_0e080b849fb67e5a11b2e7fb3578b27f359af6d4f43df4c133ddf61ed15a5312` | `dqresult-7005efbfe10b6ff7c1352ad7a39ade5a2fcab3ab` | [open](https://us-east-1.console.aws.amazon.com/gluestudio/home?region=us-east-1#/job/mlops-demo-etl/run/jr_0e080b849fb67e5a11b2e7fb3578b27f359af6d4f43df4c133ddf61ed15a5312) | [results/…d15a5312.json](https://us-east-1.console.aws.amazon.com/s3/object/mlops-demo-158711196925-us-east-1?region=us-east-1&prefix=results/jr_0e080b849fb67e5a11b2e7fb3578b27f359af6d4f43df4c133ddf61ed15a5312.json) | [booking_events-2026-12-14-s1-d15a5312.json](https://us-east-1.console.aws.amazon.com/s3/object/mlops-demo-158711196925-us-east-1?region=us-east-1&prefix=incidents/booking_events-2026-12-14-s1-d15a5312.json) |
| S2 | `jr_3838f539cc4c9c4e66a102d0a6b405a3e8b48fa173504b7efcdacfe0b3914be4` | `dqresult-08ae19a1fbb0c0eefe4b26cd6cf34e508bdbd6a2` | [open](https://us-east-1.console.aws.amazon.com/gluestudio/home?region=us-east-1#/job/mlops-demo-etl/run/jr_3838f539cc4c9c4e66a102d0a6b405a3e8b48fa173504b7efcdacfe0b3914be4) | [results/…b3914be4.json](https://us-east-1.console.aws.amazon.com/s3/object/mlops-demo-158711196925-us-east-1?region=us-east-1&prefix=results/jr_3838f539cc4c9c4e66a102d0a6b405a3e8b48fa173504b7efcdacfe0b3914be4.json) | [booking_events-2026-12-14-s2-b3914be4.json](https://us-east-1.console.aws.amazon.com/s3/object/mlops-demo-158711196925-us-east-1?region=us-east-1&prefix=incidents/booking_events-2026-12-14-s2-b3914be4.json) |
| S3 | `jr_a04fe53584ceec5da440da7620e996a83c953a6432fd04ca23b7b1e911f97a75` | `dqresult-f260b4bcca77e5d4f667b4a27390a1f1f8745649` | [open](https://us-east-1.console.aws.amazon.com/gluestudio/home?region=us-east-1#/job/mlops-demo-etl/run/jr_a04fe53584ceec5da440da7620e996a83c953a6432fd04ca23b7b1e911f97a75) | [results/…11f97a75.json](https://us-east-1.console.aws.amazon.com/s3/object/mlops-demo-158711196925-us-east-1?region=us-east-1&prefix=results/jr_a04fe53584ceec5da440da7620e996a83c953a6432fd04ca23b7b1e911f97a75.json) | [booking_events-2026-12-14-s3-11f97a75.json](https://us-east-1.console.aws.amazon.com/s3/object/mlops-demo-158711196925-us-east-1?region=us-east-1&prefix=incidents/booking_events-2026-12-14-s3-11f97a75.json) |
| S4 | `jr_f7191ca1d9e096ddcd7886be9fa58876ac325ed4439579c616451f1180e1d1bf` | `dqresult-35219e478dfc10386b71205ed5a25a3928ff4036` | [open](https://us-east-1.console.aws.amazon.com/gluestudio/home?region=us-east-1#/job/mlops-demo-etl/run/jr_f7191ca1d9e096ddcd7886be9fa58876ac325ed4439579c616451f1180e1d1bf) | [results/…80e1d1bf.json](https://us-east-1.console.aws.amazon.com/s3/object/mlops-demo-158711196925-us-east-1?region=us-east-1&prefix=results/jr_f7191ca1d9e096ddcd7886be9fa58876ac325ed4439579c616451f1180e1d1bf.json) | [booking_events-2026-12-14-s4-80e1d1bf.json](https://us-east-1.console.aws.amazon.com/s3/object/mlops-demo-158711196925-us-east-1?region=us-east-1&prefix=incidents/booking_events-2026-12-14-s4-80e1d1bf.json) |
| S5 | `jr_20611f8b0ba400e3e398ede1ba39b4d6b9b0ac95dddccc95d3aa3ae30133b9ff` | `dqresult-baa87b355a3147a4d142e23aa81461806a304e4e` | [open](https://us-east-1.console.aws.amazon.com/gluestudio/home?region=us-east-1#/job/mlops-demo-etl/run/jr_20611f8b0ba400e3e398ede1ba39b4d6b9b0ac95dddccc95d3aa3ae30133b9ff) | [results/…0133b9ff.json](https://us-east-1.console.aws.amazon.com/s3/object/mlops-demo-158711196925-us-east-1?region=us-east-1&prefix=results/jr_20611f8b0ba400e3e398ede1ba39b4d6b9b0ac95dddccc95d3aa3ae30133b9ff.json) | [booking_events-2026-12-14-s5-0133b9ff.json](https://us-east-1.console.aws.amazon.com/s3/object/mlops-demo-158711196925-us-east-1?region=us-east-1&prefix=incidents/booking_events-2026-12-14-s5-0133b9ff.json) |
| S6 | `jr_ed5b4cde9befbf297ca8362f4a2e4c0fb44e778da1629079d59b2c7a1fd0daaa` | `dqresult-d95650827b83b306c607750de4f3b2639ce993fd` | [open](https://us-east-1.console.aws.amazon.com/gluestudio/home?region=us-east-1#/job/mlops-demo-etl/run/jr_ed5b4cde9befbf297ca8362f4a2e4c0fb44e778da1629079d59b2c7a1fd0daaa) | [results/…1fd0daaa.json](https://us-east-1.console.aws.amazon.com/s3/object/mlops-demo-158711196925-us-east-1?region=us-east-1&prefix=results/jr_ed5b4cde9befbf297ca8362f4a2e4c0fb44e778da1629079d59b2c7a1fd0daaa.json) | [booking_events-2026-12-14-s6-1fd0daaa.json](https://us-east-1.console.aws.amazon.com/s3/object/mlops-demo-158711196925-us-east-1?region=us-east-1&prefix=incidents/booking_events-2026-12-14-s6-1fd0daaa.json) |
| S7 | `jr_c4337c19dede2bf095eb214bbb626ff382d542f8c1a1aa5e8e849e9756bfb8ff` | `dqresult-0d11a69689f0a65424621b1bd1522169c93a8895` | [open](https://us-east-1.console.aws.amazon.com/gluestudio/home?region=us-east-1#/job/mlops-demo-etl/run/jr_c4337c19dede2bf095eb214bbb626ff382d542f8c1a1aa5e8e849e9756bfb8ff) | [results/…56bfb8ff.json](https://us-east-1.console.aws.amazon.com/s3/object/mlops-demo-158711196925-us-east-1?region=us-east-1&prefix=results/jr_c4337c19dede2bf095eb214bbb626ff382d542f8c1a1aa5e8e849e9756bfb8ff.json) | [booking_events-2026-12-14-s7-56bfb8ff.json](https://us-east-1.console.aws.amazon.com/s3/object/mlops-demo-158711196925-us-east-1?region=us-east-1&prefix=incidents/booking_events-2026-12-14-s7-56bfb8ff.json) |
| S8 | `jr_160446349b8f04597887896c3ef7a71a6a67f1304b744d07011c379afc9aa98e` | `dqresult-dedf8a55b9f35b405a9d6d034ffa083b36eb2b54` | [open](https://us-east-1.console.aws.amazon.com/gluestudio/home?region=us-east-1#/job/mlops-demo-etl/run/jr_160446349b8f04597887896c3ef7a71a6a67f1304b744d07011c379afc9aa98e) | [results/…fc9aa98e.json](https://us-east-1.console.aws.amazon.com/s3/object/mlops-demo-158711196925-us-east-1?region=us-east-1&prefix=results/jr_160446349b8f04597887896c3ef7a71a6a67f1304b744d07011c379afc9aa98e.json) | [booking_events-2026-12-14-s8-fc9aa98e.json](https://us-east-1.console.aws.amazon.com/s3/object/mlops-demo-158711196925-us-east-1?region=us-east-1&prefix=incidents/booking_events-2026-12-14-s8-fc9aa98e.json) |

Quarantined batches (S2, S3, S8): [`quarantine/2026-12-14/`](https://us-east-1.console.aws.amazon.com/s3/buckets/mlops-demo-158711196925-us-east-1?region=us-east-1&prefix=quarantine/2026-12-14/).

## Download everything locally

```powershell
aws s3 sync s3://mlops-demo-158711196925-us-east-1/incidents/ demo_backup/incidents/ --exclude "*" --include "*2026-12-14*" --profile poc-airlines
```

```powershell
aws s3 cp s3://mlops-demo-158711196925-us-east-1/results/ demo_backup/results/ --recursive --exclude "*" --include "jr_3f93*" --include "jr_0e08*" --include "jr_3838*" --include "jr_a04f*" --include "jr_f719*" --include "jr_2061*" --include "jr_ed5b*" --include "jr_c433*" --include "jr_1604*" --profile poc-airlines
```

`demo_backup/` is listed in `.gitignore`, so the files stay out of the repo.

## Notes

- The console links need an active session in account 158711196925, region N. Virginia (us-east-1).
- The Data quality result can also be read from the CLI: `aws glue get-data-quality-result --result-id <id> --profile poc-airlines`.
- The S1 data quality profile is excluded from the anomaly detection history (feedback `EXCLUDE`), so the next sets still detect a short batch.
- The baseline (backfill) runs for 2026-11-30 to 2026-12-13 are the 14 runs with `--MODE backfill`; they are not listed here.
