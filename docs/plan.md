# MLOps POC: anomaly detection on AWS (Stage 1)

Dec 12, 2026 · @Santiago

## Goal and scope

On Monday, December 14, we show a flow on AWS that detects anomalies in synthetic airline data and produces a structured incident. The final presentation is on December 21.

| In scope (our team) | Out of scope (other teams) |
| --- | --- |
| Synthetic data and scenarios | LLM agents in SOBA |
| Lakehouse on S3 (Iceberg) and Glue Data Catalog | Tickets in ServiceNow |
| Rules and Anomaly Detection with Glue Data Quality | Log monitoring in Elasticsearch |
| Custom model in SageMaker with Model Registry |  |
| Incident JSON, structured logs and IaC |  |

Message for the client: the rules detect whether the batch arrived broken; the model detects unusual behavior, such as a spike of unavailable seats, that passes every rule.

## Architecture

```text
Data generator (Python, S0 to S8)
  -> S3 raw/ (one batch per day)
  -> Glue ETL job: rules, Anomaly Detection and scoring with the model
       -> Iceberg lakehouse (Glue Data Catalog)
  -> EventBridge (job in SUCCEEDED state)
  -> Lambda: builds the incident JSON and computes severity
  -> SOBA (LLM agent) -> ServiceNow        [other teams]

SageMaker training (Isolation Forest) -> Model Registry (Approved version) -> Glue ETL job
Glue and Lambda logs -> CloudWatch Logs -> Elasticsearch   [other teams]
```

The Glue job writes a single summary; the Lambda turns it into an incident for SOBA.

## Data and scenarios

The data uses the event schema of `sftk-airlines-backend`, which the SOBA team tests with: one CSV per day, about 3,000 search and booking events plus about 6,000 check-in events, fixed seed.

Main columns: `timestamp`, `event.type`, `event.id`, `origin`, `destination`, `results_count`, `total_price`, `flight_id`. There are 28 in total: the 25 from the backend and 3 for check-in (`departure_time`, `checkin.channel`, `checkin.failure_reason`). The Glue job replaces the dots with underscores (`event_type`).

There are 14 normal days as history and nine scenarios, each one a version of the following day. Assumptions: 3% of payments end in `seats_unavailable` and 30% of searches return no results.

### Check-in (added on December 17)

Reason: the team asked to demonstrate a failure that everyone understands ("no check-in, no boarding"). It is a **business process** failure: the service responds, but a group of passengers cannot complete check-in, and technical monitoring does not see it. There was no reference in the backend, so we defined the events ourselves with the same bizevents schema.

- Events: `checkin.started` → `checkin.documents_validated` (international flights only) → `checkin.seat_confirmed` → `checkin.completed` → `checkin.boarding_pass_issued`; or `checkin.failed` with `checkin.failure_reason` (`DOC_VALIDATION`, `SEAT_UNAVAILABLE`, `TIMEOUT`, `PAYMENT_PENDING`).
- Itinerary: one flight per route and day (same `flight_id` as the bookings), 110 to 160 passengers, departure between 06:00 and 22:45. MEX-JFK and MEX-LAX are added to the 8 routes for check-in only; international routes are the ones touching MEX.
- Window: from 24 h to 1 h before departure. Channel: app 45%, web 30%, kiosk 15% and counter 10% (these last two only in the final 3 h).
- Assumptions: 3% of attempts fail, half of them retry 10 to 40 min later, 2% abandon.
- Check-in is generated after the bookings, with its own seed per flight: searches and bookings for S0, S2 to S5 and the history stay identical to the previous version. The backfill still has to be repeated, because `RowCount` and the schema change.
- **S1 changed:** it used to drop random rows; now the file is cut off and only the first complete hours arrive (~40% of the rows). Random sampling broke the check-in completed / boarding pass pairs, and the model confused it with S7. A truncated file is also the realistic case.

| ID | Scenario | Injection | Detected by | Expected result |
| --- | --- | --- | --- | --- |
| S0 | Normal day | None | Nothing | No incident |
| S1 | Incomplete load | The file is cut off: only the first hours arrive (~40% of the rows) | `RowCount` | Incident |
| S2 | Booking without flight | 30% without `flight_id` | `Completeness` | Incident |
| S3 | Wrong currency | `total_price` x18 in 30% | `Mean` rule on `total_price` (fixed range) | Incident |
| S4 | Unavailable seats | Spike on JFK-LAX, 13:00 to 17:00 (booking conversion unchanged) | Model | Incident |
| S5 | Searches with no results | Spike from 09:00 to 12:00 | Model | Incident |
| S6 | International check-in blocked | 60% of attempts on flights from MEX fail with `DOC_VALIDATION`, 10:00 to 14:00 | Model (check-in detector) | `medium` incident |
| S7 | Boarding pass not issued | In the app, check-in completes but no pass is issued, 15:00 to 19:00 | Model (check-in detector) | `medium` incident |
| S8 | Passes without check-in | 4% of passengers get a pass without a completed check-in | Rule `checkin_bp_has_checkin` | `high` incident + quarantine |
| S9 | Combined, for the live run | S2 + S3 + S7 in one file | Two static rules + model (check-in detector) | `high` incident + quarantine, 3 findings |

**Live run with a combined scenario (December 18; replaces the extra S0-S8 sets of December 17).** The presentation must show a run produced in that moment, not only results prepared beforehand. Set 2026-12-14 (S0 to S8, already run) stays as the "past" results; for each session there is one file of **S9 = S2 + S3 + S7**: bookings without `flight_id`, prices x18 and the app issuing no boarding pass from 15:00 to 19:00, in a single CSV. One run shows two static rules failing in Glue and the model finding, and the incident (`high`, quarantined) carries the three findings. The three failures do not interfere: S2 and S3 touch bookings and prices, S7 touches check-in. Files: `S9_2026-12-15` (test run), `S9_2026-12-17` (afternoon session of December 18; the model also flags 19:00) and **`S9_2026-12-16` (presentation on the 21st**, the cleanest). Each has its own seed and date, and its row count is set to the history mean (8,767) so that `RowCount` passes (S7 removes boarding passes). Repeating a file is safe: the batch goes to quarantine and `RowCount` is normal. The infrastructure does not change (the account no longer has IAM write permissions); a run takes 3 to 5 minutes, covered by showing the results already in the account. Steps: `docs/live_run.md`. Reference workbooks (CSV unchanged, anomalies in red): `data_generator/export_anomalies.py`.

- Only S1 depends on the history (`DetectAnomalies`); S2, S3 and S8 use fixed thresholds and S4 to S7 use a model that does not change when scenarios run.
- **Feedback to Data Quality:** when `DetectAnomalies` fails, `demo.py scenario` marks the run's profile with `EXCLUDE` (`put_data_quality_profile_annotation`), so the anomaly does not enter the history and S1 can be repeated with another date. Verified on December 17 with S1 of 2026-12-14: the 9 statistics of the profile ended up with `InclusionAnnotation = EXCLUDE`.

`scenarios.csv` stores the anomalous hours (ground truth). The original CSV (286 events) only serves as a format reference: it is too small to train on.

## Data Quality and model

**Glue Data Quality** runs inside the Glue ETL job:

- Rules: `IsComplete "event_id"`, `IsUnique "event_id"`, `flight_id` completeness > 0.95 on `booking.*` events only (derived column `booking_flight_id_complete` with `Mean`; Glue 5.1 rejected `CustomSQL`) and `Mean "total_price" between 100 and 1000`.
- Check-in rules (columns derived in the Glue job, null outside the events they apply to):
  - `Mean "checkin_bp_has_checkin" > 0.99`: every boarding pass has a `checkin.completed` for the same booking and flight in the batch. Fails in S8 (0.96).
  - `Mean "checkin_in_window" > 0.99`: every `checkin.started` falls between 24 h and 1 h before departure.
  - Pending: "every check-in matches an existing booking". The generator's bookings are for flights 1 to 45 days later, so there is no match within the batch; it requires reading the Iceberg table.
- Results published in Glue (API `list-data-quality-results`, context `booking_events_dq`) and as CloudWatch metrics. They do not appear in the catalog table's tab because the job reads the CSV from S3.
- Anomaly Detection only with `DetectAnomalies "RowCount"`. Review on December 13: the global completeness of `flight_id` and the mean `total_price` of S0 fall outside the history's range (false positive), and in S4 completeness rises with the booking spike, so those two are not used with `DetectAnomalies`.
- Analyzers: `RowCount`, `Completeness "flight_id"`, `Mean "total_price"`, `Completeness "checkin_channel"`.
- Anomaly Detection enabled. Use FIXED mode, because the synthetic data has no trend.
- It requires at least 3 data points ([AWS](https://docs.aws.amazon.com/glue/latest/dg/data-quality-anomaly-detection.html)); we use 14.
- An anomaly is absorbed as a normal value if no feedback is given. Before each rehearsal it must be excluded or the history rebuilt.

**Custom model:** Isolation Forest (scikit-learn).

- Unit of analysis: 1-hour windows.
- **One detector per process** (change on December 17), each with its own Isolation Forest and threshold, in the same `model.joblib`:
  - `booking`: `unav_count`, `unav_rate` (`seats_unavailable` over payments + 5) and `zero_rate` (searches with no results over searches + 5).
  - `checkin`: `ci_fail_rate` (`checkin.failed` over `checkin.started` + 5) and `ci_bp_gap` (completed check-ins without a pass over completed + 5).
  - Why: with a single 5-feature model, S6 (failure rate from 0.02 to 0.37) did not drop below the threshold: one out-of-range feature gets diluted among the others.
  - `model_finding` runs both and returns the finding furthest from its threshold (the contract carries only one). It adds `detector`, and for check-in: `process`, `top_reason`, `top_channel`, `top_origin` (if they account for ≥60%), `affected_passengers` and `affected_flights`.
- Threshold: 2nd percentile of the training score. An incident only happens with 2 or more consecutive flagged hours.
- Training in a SageMaker training job with the 14 normal days.
- The model is registered in Model Registry with its metrics; the Glue job uses the latest `Approved` version.
- Batch scoring inside the Glue job, no endpoint. Use the same scikit-learn version for training and scoring: 1.4.2 (SageMaker container `1.4-2` and Glue 5.1 with `--additional-python-modules`).
- Each flagged window carries a score and the feature that deviates the most.

Local test (scikit-learn 1.9.1, repeated on December 13 with 1.4.2 and seeds 42, 1, 2 and 3 with the same result): flags the hours of S4 and S5 and produces no incident for S0 to S3. The configuration was tuned against these same scenarios; with real data it has to be recalibrated.

Local test on December 17 (with check-in, 1.4.2): with seed 42, S4 flags 13-16, S5 9-11, S6 10-13 (`DOC_VALIDATION`, MEX, 91 passengers, 7 flights), S7 15-18 (app channel, 127 passengers), and S0 to S3 and S8 have no model incident. Seeds 1, 2 and 3 detect the same; in two cases S6 or S7 add the adjacent hour, and with seed 1 S6 also flags 06:00 and 07:00 (few check-ins at that hour).

Automatic retraining and drift monitoring are left for the next phase.

## Integration contract with SOBA (proposal)

The Lambda always stores the JSON in `s3://<bucket>/incidents/`. If `SOBA_WEBHOOK_URL` is set, it also sends it by HTTP POST. That way the demo works even if SOBA is not ready.

```json
{
  "schema_version": "1.0",
  "correlation_id": "booking_events-2026-12-14-run-001",
  "detected_at": "2026-12-15T10:00:00Z",
  "dataset": "booking_events",
  "batch_date": "2026-12-14",
  "severity": "medium",
  "findings": [
    {
      "source": "isolation_forest",
      "model_version": 1,
      "anomalous_windows": ["13:00", "14:00", "15:00", "16:00"],
      "reason": "unav_rate",
      "top_route": "JFK-LAX",
      "sample": [{"event_id": "booking.seats_unavailable-<ms>"}]
    }
  ]
}
```

- `severity` is computed by the Lambda with fixed rules, not by the LLM: `high` if a static rule fails (and the batch goes to `quarantine/`), `medium` if there are only anomalies (`DetectAnomalies` or the model). That is why S1 comes out `medium`.
- `correlation_id` prevents duplicate tickets and lets logs be traced in Elasticsearch.
- The sample carries at most 5 records.
- Check-in findings (December 17): new **optional** fields in the model finding (`detector`, `process`, `top_reason`, `top_channel`, `top_origin`, `affected_passengers`, `affected_flights`). They do not remove or change fields, so `schema_version` stays at 1.0; the SOBA team must be told. S6 example: `"reason": "ci_fail_rate", "top_reason": "DOC_VALIDATION", "top_origin": "MEX", "affected_passengers": 91`.

## Environment and IaC

Environment confirmed on December 12: Pluralsight AI cloud sandbox. Tests passed for S3, IAM, CloudFormation, Glue with Data Quality, EventBridge, Lambda, a SageMaker training job and Model Registry.

| Topic | Published limit |
| --- | --- |
| Glue | 3 jobs, 4 DPU in total, 6 DPU-hours of job runs ([AWS sandbox](https://help.pluralsight.com/hc/en-us/articles/24425443133076-AWS-cloud-sandbox)) |
| Lambda and IAM | 10 functions and 10 roles |
| Regions | `us-east-1` and `us-west-2` |
| SageMaker | AI sandbox only: 3 hours per session, 3 training jobs, no GPU ([AI sandboxes](https://help.pluralsight.com/hc/en-us/articles/24564569570580-AI-sandboxes)) |
| Access to the AI sandbox | Skills Enterprise or AI + Data plan |

The Glue limits in the table are the ones published for the standard sandbox; there are no figures for the AI sandbox. The test used the scikit-learn 1.2-1 container and `ml.m5.large`. Anomaly Detection was still untested: the AWS documentation does not say which Glue versions support it in ETL, so it was the first thing tested on Glue 5.1 (it works).

**IaC:** Terraform (decided on December 13, instead of CloudFormation), with local state in `infra/` because the sandbox is ephemeral. CDK was ruled out because its bootstrap creates additional roles.

- `deploy.sh`: `terraform apply` and uploads the scripts.
- `backfill.sh`: generates the 14 days, trains, registers the model and builds the Data Quality history.
- `run_scenario.sh S1`: runs a scenario.
- `destroy.sh`: deletes the model packages (created by training, not by Terraform) and then runs `terraform destroy`; the bucket uses `force_destroy`.

When the sandbox is deleted, the history and the model are lost, which is why `backfill.sh` is mandatory. A test run took 154 s with 2 DPU. At that rate, 20 runs (14 of history and 6 scenarios) add up to about 1.7 DPU-hours, and the 14 of the backfill to about 36 minutes, within the 3-hour session.

### Permanent account `poc-airlines` (December 17)

Reason: we were given a permanent account (158711196925) for the POC, so the Data Quality history and the model are no longer lost every 3 hours. The sandbox remains as plan B.

- **Region `us-east-1`**, even though the profile defaults to `us-east-2`: the account's other resources are in `us-east-1`, and the SageMaker scikit-learn image is already tested there.
- **Terraform with the `poc-airlines` workspace** and `infra/env/poc-airlines.tfvars`. The state lives in `infra/terraform.tfstate.d/poc-airlines/` (local, not versioned); the `default` workspace is still the sandbox. Pending: move the permanent account's state to an S3 bucket.
- **Shared account:** there are buckets and Lambdas from other projects; everything of ours carries the `mlops-demo` prefix.
- **IAM blocker:** the `data-management` permission set allows S3, Glue, SageMaker, Lambda, EventBridge and CloudWatch, but only read access to IAM. Terraform could not create the 3 roles and, without `iam:PassRole`, a role could not be assigned to the Glue job, the Lambda or the training job. We asked the administrator for the policy in `infra/deploy_permissions.json` (roles `mlops-demo-*` and `PassRole` only towards Glue, Lambda and SageMaker).
- **Deployed without IAM:** bucket, Glue job code, catalog database, Model Package Group and the Lambda log group; data uploaded to `raw/`. The 3 roles, the Glue job, the Lambda, the EventBridge rule and training were missing.
- **IAM resolved on December 17:** the administrator added the managed policy `IAMFullAccess` to the permission set (broader than requested). Without restarting the session, `apply` created the remaining 12 resources; the infrastructure is complete (21 resources). Studio is not available in the account: the model is shown from the training job and with `aws sagemaker list-model-packages`.
- **Credentials:** access is through IAM Identity Center (`aws configure sso` on the `poc-airlines` profile; renew with `aws sso login --profile poc-airlines`).

### Results in the permanent account (December 17)

Backfill: 14 runs `SUCCEEDED` (92 to 244 s each), training job with the same metrics as locally (booking threshold −0.7142, check-in threshold −0.6889, 339 windows) and model v1 `Approved`. Set 2026-12-14 (run IDs and links in [demo_runs.md](demo_runs.md)):

| ID | Failed rules | Model | Incident |
| --- | --- | --- | --- |
| S0 | None | No finding | None |
| S1 | `DetectAnomalies "RowCount"` (3,500 against a lower bound of 8,525) | No finding | `medium` |
| S2 | `Mean "booking_flight_id_complete" > 0.95` | No finding | `high` + quarantine |
| S3 | `Mean "total_price_num" between 100 and 1000` | No finding | `high` + quarantine |
| S4 | None | `booking`, 13-16, JFK-LAX, score −0.7861 | `medium` |
| S5 | None | `booking`, 9-11, `zero_rate` | `medium` |
| S6 | None | `checkin`, 10-13, `DOC_VALIDATION`, MEX, 91 passengers, 7 flights | `medium` |
| S7 | None | `checkin`, 15-18, app channel, 127 passengers, 13 flights | `medium` |
| S8 | `Mean "checkin_bp_has_checkin" > 0.99` | No finding | `high` + quarantine |

## Plan and acceptance criteria

| When | Work |
| --- | --- |
| Saturday 12 | Permissions test, repo, base IaC, data generator |
| Sunday 13 | Glue job with Data Quality, model, Lambda, backfill, scenarios |
| Monday 14 | Partial demo: S0, S1 and S4; agree on the contract with SOBA |
| 15 to 18 | Integration with SOBA, ServiceNow and Elasticsearch; S2 and S3 |
| 19 and 20 | Rehearsal, screenshots and backup video |
| Monday 21 | Presentation |

The first stage is done when:

- [ ] `deploy.sh` and `backfill.sh` bring everything up from scratch
- [x] S0 produces no incident
- [x] S1 to S8 each produce a valid JSON in `incidents/` (December 17, permanent account)
- [x] The model flags hours 13 to 16 in S4, 9 to 11 in S5, 10 to 13 in S6 and 15 to 18 in S7
- [x] S8 comes out `high` and quarantined by the passes-without-check-in rule
- [ ] Every log includes `correlation_id`
- [ ] `destroy.sh` leaves no active resources

## Risks and open items

| Risk or open item | Plan |
| --- | --- |
| The 3-hour sandbox session expires before or during the demo | Use the permanent account; the sandbox and a backup video are plan B |
| It is not known how SOBA receives data | Bring the proposed contract on Monday |
| False positives on S0 | Tune the rules, the data variation and the model threshold |
| SageMaker takes longer than expected | Train locally for Monday and migrate later |
| ServiceNow and Elasticsearch undefined | Confirm on Monday who provides the instances |

## Instructions for Claude Code

1. Read this whole document and propose a plan before writing code.
2. Check the current AWS documentation for the Anomaly Detection configuration in Glue ETL and for the Glue and scikit-learn versions.
3. Use Python and Terraform, with region and names as variables. Use scikit-learn 1.4.2 in the training job (container 1.4-2) and on Glue 5.1.
4. Repo layout: `infra/`, `data_generator/`, `glue/`, `ml/`, `lambda/`, `scripts/`, `tests/`, `docs/`.
5. The generator is already in `data_generator/` (`generate.py` and `check_detection.py`); add tests. The CSV files in `data_generator/data/` are not versioned: create them with `python3 generate.py` from that folder. Then: infrastructure, Glue job, model, Lambda, scripts.
6. The Glue job validates, scores, writes to Iceberg and leaves a JSON summary in `results/`. If a rule fails, the batch goes to `quarantine/`.
7. EventBridge listens for the Glue job's `SUCCEEDED` and the Lambda reads that summary. That way an incident brings together rules, anomalies and the model.
8. No credentials in the repo; least-privilege roles.
9. Ask for confirmation before creating or deleting resources in AWS.
