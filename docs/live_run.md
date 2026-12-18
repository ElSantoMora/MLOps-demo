# Live run: scenario S9 by hand

How to run the combined scenario **S9** live, by hand, and what to show while it runs. S9 puts three failures in one file:

| Part | Failure | Caught by | Where it shows |
| --- | --- | --- | --- |
| S2 | 30% of bookings without `flight_id` | Static rule `Mean "booking_flight_id_complete" > 0.95` | Glue → run → **Data quality** tab: *Failed* |
| S3 | `total_price` x18 in 30% of rows (another currency) | Static rule `Mean "total_price_num" between 100 and 1000` | Glue → run → **Data quality** tab: *Failed* |
| S7 | From 15:00 to 19:00 the app completes check-in but issues no boarding pass | Isolation Forest, `checkin` detector | `results/<run>.json` (`model` section) and the incident |

One run therefore produces **one incident with severity `high`, `quarantined: true` and three findings** (two rules and the model). `RowCount` stays normal (8,767 rows, the history average), so the Data Quality history is not affected.

## Which file for each session

Each file is a different day with different data. Use each one once.

| File | Session | Model finding (local check) |
| --- | --- | --- |
| `S9_2026-12-15.csv` | **Test run** (today) | 15:00-18:00, app, 133 passengers, 9 flights |
| `S9_2026-12-17.csv` | **Afternoon session** (today) | 15:00-19:00, app, 120 passengers, 7 flights |
| `S9_2026-12-16.csv` | **Presentation, December 21** | 15:00-18:00, app, 168 passengers, 14 flights |

Repeating a file is safe if something goes wrong: the batch goes to quarantine (it is not written to Iceberg) and `RowCount` is normal. It only creates a second incident with another `correlation_id`.

The reference workbook for each file is in `demo_backup/excel/S9_<date>.xlsx` (regenerate with `python data_generator/export_anomalies.py`). Its first sheet is the CSV unchanged, with the anomalies in red; the "How to find" sheet lists the filters to reach each anomaly in the CSV.

## Before the session (T-30 min)

All commands are for PowerShell at the repo root.

1. Sign in and check the identity:

   ```powershell
   aws sso login --profile poc-airlines
   ```

   ```powershell
   aws sts get-caller-identity --profile poc-airlines
   ```

2. Set the profile for this terminal and confirm the Terraform workspace (the script reads the resource names from it):

   ```powershell
   $env:AWS_PROFILE = "poc-airlines"
   ```

   ```powershell
   terraform -chdir=infra workspace show
   ```

   It must print `poc-airlines`.

3. Confirm the file is in the bucket:

   ```powershell
   aws s3 ls s3://mlops-demo-158711196925-us-east-1/raw/scenarios/ --profile poc-airlines
   ```

   The list must include `S9_2026-12-15.csv`, `S9_2026-12-16.csv` and `S9_2026-12-17.csv`.

4. Open these console tabs in **N. Virginia (us-east-1)**:
   - AWS Glue → ETL jobs → `mlops-demo-etl` → **Runs**
   - S3 → bucket `mlops-demo-158711196925-us-east-1`
   - Athena → query editor, database `mlops_demo` (queries below)
   - The CSV of the session open in Excel, and its reference workbook (only for you)

5. Athena check (test run only): run query 1 below. If the console asks for a query result location and does not let you save it, Athena is not available with the current permissions: skip Athena and use the tables in this document.

## Run it

**Option A, recommended: one command that waits and shows the incident.** It starts the run, follows it, prints the failed rules and the model finding, and waits up to 3 minutes for the incident:

```powershell
bash scripts/run_scenario.sh S9 --date 2026-12-15
```

**Option B: start the run with the AWS CLI and follow it in the console.** The arguments are in `scripts/live/S9_<date>.json`:

```powershell
aws glue start-job-run --job-name mlops-demo-etl --arguments file://scripts/live/S9_2026-12-15.json --profile poc-airlines
```

It returns a `JobRunId`. Then refresh Glue → `mlops-demo-etl` → **Runs**. The Lambda creates the incident on its own when the run succeeds.

Do not change the job parameters in the console (*Job details*): that edits the job itself and requires IAM permissions that the account no longer grants.

For the other sessions, change the date: `2026-12-17` in the afternoon and `2026-12-16` on December 21.

### Option C: AWS CloudShell (no local terminal needed)

Use this when the laptop cannot run Bash or the AWS CLI. CloudShell is a terminal inside the browser that already has the console session's credentials, so no `--profile` and no SSO login are needed. Every command below is a single line: paste it and press Enter.

1. In the AWS console, with the region set to **N. Virginia (us-east-1)**, choose the **CloudShell** icon (`>_`) in the top bar. If it is not there or access is denied, the permission set does not include CloudShell: use Option B from another machine.

2. Set the session's date. Use `2026-12-15` for the test run, `2026-12-17` for the afternoon session and `2026-12-16` on December 21:

   ```bash
   D=2026-12-15; B=mlops-demo-158711196925-us-east-1
   ```

3. Check that the file is in the bucket:

   ```bash
   aws s3 ls s3://$B/raw/scenarios/S9_$D.csv
   ```

4. Start the run and keep its ID:

   ```bash
   RUN=$(aws glue start-job-run --job-name mlops-demo-etl --arguments "{\"--INPUT_KEY\":\"raw/scenarios/S9_$D.csv\",\"--BATCH_DATE\":\"$D\",\"--SCENARIO\":\"S9\",\"--MODE\":\"scenario\"}" --query JobRunId --output text); echo $RUN
   ```

   If it returns `ConcurrentRunsExceeded`, another run is still active: wait a few seconds and repeat.

5. Follow the run. It prints the state every 20 seconds until it finishes (2 to 4 minutes). Meanwhile, the run also shows in Glue → `mlops-demo-etl` → **Runs**:

   ```bash
   while :; do S=$(aws glue get-job-run --job-name mlops-demo-etl --run-id $RUN --query JobRun.JobRunState --output text); echo "$(date +%T) $S"; case $S in SUCCEEDED|FAILED|STOPPED|TIMEOUT|ERROR) break;; esac; sleep 20; done
   ```

6. See the run summary, with the failed rules and the model finding:

   ```bash
   aws s3 cp s3://$B/results/$RUN.json - | python3 -m json.tool
   ```

7. Wait for the incident and show it. It checks every 15 seconds for up to 3 minutes:

   ```bash
   K=incidents/booking_events-$D-s9-${RUN: -8}.json; for i in $(seq 12); do aws s3 cp s3://$B/$K - 2>/dev/null | python3 -m json.tool && break; echo "$(date +%T) waiting for the incident..."; sleep 15; done
   ```

8. Optional: confirm the batch was quarantined:

   ```bash
   aws s3 ls s3://$B/quarantine/$D/$RUN/
   ```

If the CloudShell tab is closed or times out, the run keeps going on AWS, but the variables are lost. Set `D` and `B` again (step 2), take the run ID from Glue → **Runs** and set it with `RUN=jr_...`, then continue from step 5.

## What happens and how long it takes

| Time (approx.) | What you see |
| --- | --- |
| 0:00 | The run appears in Glue → Runs as *Running* |
| 2:00 - 4:00 | The run ends as *Succeeded* (Option A prints the `correlation_id`, the failed rules and the model hours) |
| +1:00 | The incident appears in `incidents/` (Option A prints it) |

Total: 3 to 5 minutes. Use that time for the results that are already there (next section).

## While it runs: results already in the account

- **Scenario set 2026-12-14** (S0 to S8): run IDs, Data quality results and incident files are in [demo_runs.md](demo_runs.md), with direct console links. Good examples: S4 (only the model sees it) and S6 (passengers who cannot check in).
- **Athena** (only scenarios that passed the static rules are in the lakehouse: S0, S1, S4, S5, S6, S7 of 2026-12-14, plus the 14 baseline days). The queries have not been run in the account yet: try them in the test run. Expected results come from the same CSV files.

1. What is in the lakehouse:

   ```sql
   SELECT batch_date, scenario, count(*) AS events
   FROM mlops_demo.booking_events
   GROUP BY 1, 2
   ORDER BY 1, 2;
   ```

   Expected for 2026-12-14: S0 9,183 · S1 3,500 (the cut file) · S4 9,183 · S5 9,183 · S6 8,975 · S7 9,060.

2. S7: the app completes check-in but issues no boarding pass:

   ```sql
   SELECT hour(date_parse("timestamp", '%m/%d/%Y, %l:%i:%s %p')) AS hour,
          count_if(event_type = 'checkin.completed') AS app_checkins_completed,
          count_if(event_type = 'checkin.boarding_pass_issued') AS app_boarding_passes
   FROM mlops_demo.booking_events
   WHERE batch_date = '2026-12-14' AND scenario = 'S7' AND checkin_channel = 'app'
   GROUP BY 1
   ORDER BY 1;
   ```

   Expected: equal columns all day except 15:00 (44 vs 1), 16:00 (27 vs 0), 17:00 (32 vs 0) and 18:00 (25 vs 0).

3. S4 versus a normal day: seats unavailable per hour:

   ```sql
   SELECT hour(date_parse("timestamp", '%m/%d/%Y, %l:%i:%s %p')) AS hour,
          count_if(scenario = 'S0' AND event_type = 'booking.seats_unavailable') AS s0_normal,
          count_if(scenario = 'S4' AND event_type = 'booking.seats_unavailable') AS s4_spike
   FROM mlops_demo.booking_events
   WHERE batch_date = '2026-12-14' AND scenario IN ('S0', 'S4')
   GROUP BY 1
   ORDER BY 1;
   ```

   Expected: S4 jumps at 13:00 (16), 14:00 (7), 15:00 (12) and 16:00 (10); S0 stays between 0 and 2.

4. S6: why check-in fails:

   ```sql
   SELECT checkin_failure_reason, origin, count(*) AS failures
   FROM mlops_demo.booking_events
   WHERE batch_date = '2026-12-14' AND scenario = 'S6' AND event_type = 'checkin.failed'
   GROUP BY 1, 2
   ORDER BY 3 DESC
   LIMIT 5;
   ```

   Expected: `DOC_VALIDATION` from Mexico City (MEX) with 125 failures, far above the other reasons (23, 14, 13).

5. S5 versus a normal day: share of searches with no results:

   ```sql
   SELECT hour(date_parse("timestamp", '%m/%d/%Y, %l:%i:%s %p')) AS hour,
          round(avg(CASE WHEN scenario = 'S0' THEN IF(results_count = '0.00', 1.0, 0.0) END), 2) AS s0_share,
          round(avg(CASE WHEN scenario = 'S5' THEN IF(results_count = '0.00', 1.0, 0.0) END), 2) AS s5_share
   FROM mlops_demo.booking_events
   WHERE batch_date = '2026-12-14' AND scenario IN ('S0', 'S5') AND event_type = 'flight.searched'
   GROUP BY 1
   ORDER BY 1;
   ```

   Expected: from 09:00 to 11:00 about 0.87-0.90 in S5 against about 0.21-0.34 in S0.

## After the run: what to show

1. **Glue → Runs → the S9 run → Data quality tab:** two rules *Failed* (`booking_flight_id_complete` and `total_price_num`), the other five *Passed*.
2. **S3 → `quarantine/<date>/<run id>/`:** the CSV copied there, because a static rule failed.
3. **S3 → `results/<run id>.json`:** the `rules` list with the two failures and the `model` section: `"detector": "checkin"`, `"anomalous_windows": ["15:00", ...]`, `"top_reason": "BOARDING_PASS_NOT_ISSUED"`, `"top_channel": "app"`, affected passengers and flights.
4. **S3 → `incidents/booking_events-<date>-s9-<last 8 of the run id>.json`:** `"severity": "high"`, `"quarantined": true` and three findings: two `glue_dq_rule` and one `isolation_forest`.
5. **The CSV in Excel:** show where each failure is, using the filters from the reference workbook (empty `flight_id` in bookings, prices above 1,000, app check-ins from 3 PM with no boarding pass).

## If something goes wrong

| Problem | What to do |
| --- | --- |
| `ExpiredTokenException` or "Token has expired" | `aws sso login --profile poc-airlines` and repeat the command; a run that already started keeps going on AWS |
| `ConcurrentRunsExceeded` | Another run is still active; wait a few seconds (Option A retries on its own) |
| The run ends as *Failed* | Open the run in Glue: the error message is on the run; details in CloudWatch → `/aws-glue/jobs/error`. Show the 2026-12-14 results instead |
| No incident after 3 minutes | The `results/<run id>.json` already has everything; check CloudWatch → `/aws/lambda/mlops-demo-incident` |
| `no existe S9_<date>.csv` (Option A) | The CSV files are not generated locally: `cd data_generator; python generate.py` (the run itself reads the copy in S3) |
