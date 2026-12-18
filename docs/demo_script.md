# Demo script: anomaly detection on AWS

Duration: ~40 minutes plus questions. Audience: the client and the SOBA, ServiceNow and Elasticsearch teams.
Environment: permanent account `poc-airlines` (158711196925), region `us-east-1`. Updated on December 17 with that account's real results.

**Core idea (say it at the start and at the close):**
> The rules detect whether the batch arrived broken. The model detects unusual behavior that passes every rule, such as passengers who cannot check in. And everything ends in a structured incident, with severity and traceability, ready for an agent to open the ticket.

| # | Block | Min | What is shown |
| --- | --- | --- | --- |
| 0 | Preparation (before the meeting) | — | — |
| 1 | The problem | 2 | Nothing (talk only) |
| 2 | Architecture | 3 | README diagram |
| 3 | The data and the scenarios | 3 | S3 `raw/`, scenario table |
| 4 | What was prepared beforehand: history and model | 4 | Glue runs, training job, model version |
| 5 | S0: a normal day | 3 | Live run, summary, no incident |
| 6 | S1: an incomplete batch arrives | 4 | Live run, Data quality tab, incident |
| 7 | S4: something odd that passes every rule | 6 | Live run, model result, Athena |
| 8 | S6: passengers who cannot check in | 6 | Live run, check-in incident, Athena |
| 9 | Traceability | 3 | CloudWatch Logs Insights with `correlation_id` |
| 10 | Integration and next steps | 3 | Contract with SOBA |
| 11 | Questions | — | — |

---

## 0. Preparation

**Why it matters:** the account is permanent, so the Data Quality history and the model are already in place (no backfill needed). But each scenario set runs only once: there are 4 sets with different dates and each session uses one.

| Set (`--date`) | Use |
| --- | --- |
| 2026-12-14 | Already run on December 17 (S0 to S8). Its incidents stay in S3 as a **backup**; run IDs and links in [demo_runs.md](demo_runs.md) |
| 2026-12-15 | Test session with the team |
| **2026-12-16** | **Demo on the 21st** (the cleanest: every scenario flags exactly its hours) |
| 2026-12-17 | Extra session or rehearsal (S7 also flags 19:00) |

| When | What |
| --- | --- |
| T-60 min | Sign in: `aws sso login --profile poc-airlines`. Validate: `aws sts get-caller-identity --profile poc-airlines` |
| T-50 min | In the terminal: `$env:AWS_PROFILE = "poc-airlines"`, and `terraform -chdir=infra workspace show` must print `poc-airlines` (the scripts read resource names from there) |
| T-45 min | Confirm the demo set has not been run: `aws s3 ls s3://mlops-demo-158711196925-us-east-1/incidents/ \| findstr 2026-12-16` must print nothing |
| T-30 min | Open the console tabs (list below) in **N. Virginia (us-east-1)**. The account is shared: filter by `mlops-demo` |
| T-15 min | Athena: try the block 7 query with set 2026-12-14. If the console asks for a results location and does not let you save it (the permission set lacks `athena:UpdateWorkGroup`), ask the administrator or use the tables in this script as backup |
| T-10 min | Logs Insights: select the groups `/aws-glue/jobs/output` and `/aws/lambda/mlops-demo-incident` |
| T-5 min | Have the backup at hand: incidents of 2026-12-14 in `incidents/`, screenshots, the README JSON examples and the anomaly workbook (`python data_generator/export_anomalies.py --date 2026-12-16`) to show where the model found each anomaly in the data |

**Tabs open, in the order they are used:**

1. README on GitHub (diagram)
2. S3 → bucket `mlops-demo-158711196925-us-east-1`
3. AWS Glue → ETL jobs → `mlops-demo-etl` → Runs
4. SageMaker AI → Training → Training jobs → `mlops-demo-train-20261217-194432`
5. Athena → query editor, database `mlops_demo`
6. CloudWatch → Logs Insights
7. Lambda → `mlops-demo-incident` → Monitor
8. Terminal (PowerShell) at the repo root, with `AWS_PROFILE` set

SageMaker Studio is not available in the account: the registered model version is shown through the CLI (block 4).

**Demo commands** (from PowerShell; they run in Git Bash underneath):

```powershell
bash scripts/run_scenario.sh S0 --date 2026-12-16
```

**Timing trick:** each scenario takes 2 to 4 min in Glue and about 1 more minute in the Lambda. Launch it **at the start** of its block and talk while it runs.

---

## 1. The problem (2 min)

**What to say:**
- An airline receives thousands of events every day: searches, bookings, payments and check-in.
- There are two different kinds of problems:
  - **The batch arrived broken:** incomplete, with empty fields or with prices in another currency. Rules catch it.
  - **The business behaves oddly:** suddenly many customers cannot find a seat on a route, or passengers on an international flight cannot complete check-in. The data is "well formed" and passes any rule, but something is going on.
- Anyone understands the check-in case: **no check-in, no boarding**. And the system can be "up", responding without errors, while a group of passengers cannot finish. Technical monitoring does not see it.
- Today a person finds out late. The POC detects it automatically and produces an incident that an agent (SOBA) turns into a ticket.

**Hook question:** "How long does it take you today to find out that passengers on a route cannot check in?"

## 2. Architecture (3 min)

**Show:** the flow diagram in the README.

**What to say, following the diagram from left to right:**
1. Every day a CSV lands in S3 (`raw/`).
2. A **Glue job** does all the processing in one step:
   - **Glue Data Quality**: fixed rules and anomaly detection against the history.
   - **Custom model** (Isolation Forest) trained in **SageMaker** and versioned in **Model Registry**. The job downloads it and runs it in the same step: there is no endpoint running.
   - It stores the good data in an **Iceberg lakehouse** that Athena can query; bad data goes to quarantine.
3. When the job finishes, **EventBridge** triggers a **Lambda** that builds the incident.
4. The incident is stored in S3 and, once SOBA is ready, sent by webhook.

**Highlight:**
- **Serverless:** no servers or endpoints running; you pay per execution.
- **Everything is code:** Terraform creates the whole environment (21 resources). The same code brings up a sandbox or this permanent account.
- The Lambda decides the **severity** with fixed rules, not the LLM: it is auditable.

## 3. The data and the scenarios (3 min)

**Show:** S3 → `raw/baseline/` (14 files) and `raw/scenarios/` (36 files: 9 scenarios × 4 dates). Then the scenario table in the README.

**What to say:**
- The data is synthetic, but it uses **the same schema** as the airline backend the SOBA team tests with, plus 3 check-in columns we defined (28 in total). About 9,000 events per day: ~3,000 searches and bookings and ~5,800 check-in events.
- Check-in follows the real process: start → document validation (international flights) → seat → check-in completed → boarding pass, or a failure with its reason. By channel: app, web, kiosk and counter.
- There are **14 normal days** used as history and **9 versions of each test day**, each with an injected problem. So we know exactly what should be detected (ground truth).
- Today we show four: **S0** (normal), **S1** (caught by the rules), **S4** and **S6** (caught only by the model).

## 4. What was prepared beforehand: history and model (4 min)

**Show:**
1. **Glue → Runs:** the 14 backfill runs (`--MODE backfill` under *Input arguments*), all `Succeeded`, 2 to 4 minutes each.
2. **SageMaker AI → Training jobs → `mlops-demo-train-20261217-194432`:** `Completed` in 90 s, scikit-learn 1.4-2 image, `ml.m5.large` instance without GPU. **Metrics** tab: `threshold` = −0.7142 (bookings), `checkin_threshold` = −0.6889 (check-in), `train_windows` = 339 hours, `train_days` = 14.
3. **The approved version**, in the terminal:
   ```powershell
   aws sagemaker list-model-packages --model-package-group-name mlops-demo-isolation-forest --query "ModelPackageSummaryList[].[ModelPackageVersion,ModelApprovalStatus]" --output table
   ```
   Result: version `1`, `Approved`.

**What to say:**
- **Data Quality needs history** to know what is normal. That is why we ran the job 14 times, once per day. From the fourth day on it can already tell whether a value is anomalous.
- The **model** is **two detectors**, one per business process:
  - **Bookings:** how many payments fail because the seat is unavailable, what share they represent, and what share of searches finds no flights.
  - **Check-in:** what share of attempts fails and how many completed check-ins get no boarding pass.
  - Splitting them was a design decision: with a single model, the check-in failure got diluted among the booking signals and was not detected.
- The model is **versioned and approved** in Model Registry. The Glue job always uses the latest approved version: to change models, a new one is registered and approved, without touching the pipeline.
- The training job metrics on AWS are **identical** to the local test: the same code runs on both sides.

## 5. S0: a normal day (3 min)

**Launch at the start of the block:** `bash scripts/run_scenario.sh S0 --date 2026-12-16`

**While it runs, explain the Data Quality rules** (see `README.md`, "What each part detects"):
- `event_id` complete and unique.
- `flight_id` present in bookings.
- Average price within a reasonable range.
- Every boarding pass has a completed check-in, and every check-in starts between 24 h and 1 h before the flight.
- Row count compared with the history (Anomaly Detection).

**Show the result:**
1. Glue → Runs → the S0 run → **Data quality** tab: all 7 rules *Passed*.
2. S3 → `results/<run>.json`: every rule `Passed` and `"model": null`.
3. S3 → `incidents/`: **nothing new** (the script waits 3 minutes and confirms it).

**What to say:**
- "This may be the most important result: **a normal day makes no noise.** A system that alerts every day ends up ignored."
- During the design we **removed two detectors** that gave false positives on normal days. It was a deliberate decision so that the alert is credible.

## 6. S1: an incomplete batch arrives (4 min)

**Launch at the start of the block:** `bash scripts/run_scenario.sh S1 --date 2026-12-16`

**While it runs, explain:**
- The file was cut off mid-load: only the first hours of the day arrived (~40% of the rows).
- No fixed rule catches it, because nobody wrote "at least 8,500 rows must arrive". **Glue learned it from the history.**

**Show the result:**
1. Glue → Runs → the S1 run → **Data quality** tab: `DetectAnomalies "RowCount"` *Failed*, the others *Passed*.
2. S3 → `incidents/booking_events-2026-12-16-s1-*.json`. Open it and read:
   - `"source": "glue_dq_anomaly"`
   - `"message": "RowCount of 3482.0 is lower than the detected lower bound of …"` (in the December 17 rehearsal: 3,500 against a bound of 8,525)
   - `"severity": "medium"`
3. In the terminal, the script's line about the Data Quality feedback: the run was excluded from the history (the script's messages are in Spanish: "feedback a Data Quality: run … excluido de la historia").

**What to say:**
- The message is **readable by a person and by an LLM**: it says what was measured, what the bound was and how much arrived.
- **Severity:** if a fixed rule fails (corrupt data), it is `high` and the batch goes to quarantine so it does not pollute the lakehouse. If it is a statistical anomaly, it is `medium`.
- **Feedback:** if nobody tells Glue that this was an anomaly, it absorbs it as "normal" and next time it no longer detects it. The pipeline marks that run as excluded from the history automatically. In production a person or the agent would confirm that step.

## 7. S4: something odd that passes every rule (6 min) ★ key moment

**Launch at the start of the block:** `bash scripts/run_scenario.sh S4 --date 2026-12-16`

**While it runs, explain:**
- Between 1 and 5 in the afternoon, on the **New York → Los Angeles** route, many payments fail because the seat is no longer available. It could be an inventory problem, a broken integration or a bug.
- **The batch is perfect:** same number of rows, every field filled, normal prices. **No rule will detect it.**

**Show the result:**
1. Glue → Runs → the S4 run → **Data quality** tab: **all 7 rules *Passed***. Data Quality sees nothing.
2. S3 → `results/<run>.json` → `"model"` section. This is where the model result is (it does not appear in the Data quality tab because it is custom code, not a Glue rule):
   - `"model_version": 1` and `"detector": "booking"`
   - `"anomalous_windows": ["13:00", "14:00", "15:00", "16:00"]`: exactly the injected hours.
   - `"top_route": "JFK-LAX"`: where to look.
   - `"reason": "unav_count"`: which signal triggered the alert.
   - `"min_score"` (≈ −0.79) against `"threshold"` (−0.7142): how far from normal the worst hour was.
   - `"sample"`: 5 concrete events so the agent or the analyst goes straight to the data.
3. S3 → `incidents/booking_events-2026-12-16-s4-*.json`: the same finding with `"severity": "medium"`.
4. **Athena (impact visual):** compare S0 and S4 hour by hour.
   ```sql
   SELECT hour(date_parse("timestamp", '%m/%d/%Y, %l:%i:%s %p')) AS hour,
          count_if(scenario = 'S0' AND event_type = 'booking.seats_unavailable') AS s0_normal,
          count_if(scenario = 'S4' AND event_type = 'booking.seats_unavailable') AS s4_spike
   FROM mlops_demo.booking_events
   WHERE batch_date = '2026-12-16' AND scenario IN ('S0', 'S4')
   GROUP BY 1
   ORDER BY 1;
   ```
   Expected result with set 2026-12-16 (key rows):

   | hour | s0_normal | s4_spike |
   | --- | --- | --- |
   | 12 | 0 | 0 |
   | **13** | 0 | **13** |
   | **14** | 0 | **11** |
   | **15** | 0 | **10** |
   | **16** | 1 | **9** |
   | 17 | 0 | 0 |

   Point out that outside 13 to 16 both scenarios stay between 0 and 1, and that in those four hours S4 shoots up: they are the same hours the model flagged.

**What to say:**
- "This is what rules cannot do: **detect a behavior**, not malformed data."
- The model does not just say "something is off": it says **when, where and why**, which is what the investigator needs.
- It only alerts with **2 or more consecutive** odd hours: a single isolated hour can be noise.

## 8. S6: passengers who cannot check in (6 min) ★ the case everyone understands

**Launch at the start of the block:** `bash scripts/run_scenario.sh S6 --date 2026-12-16`

**While it runs, explain:**
- From 10:00 to 14:00, **document validation** fails on international flights departing from Mexico City. The service responds, there are no technical errors: 60% of those passengers simply cannot finish their check-in.
- For technical monitoring everything is green. For the passenger, they cannot board.

**Show the result:**
1. Glue → Runs → the S6 run → **Data quality** tab: once again, **everything *Passed***.
2. S3 → `incidents/booking_events-2026-12-16-s6-*.json`. Read it in business language:
   - `"detector": "checkin"`, `"process": "checkin"`
   - `"anomalous_windows": ["10:00", "11:00", "12:00", "13:00"]`
   - `"top_reason": "DOC_VALIDATION"`: the failure reason.
   - `"top_origin": "MEX"`: where the affected flights depart from.
   - `"top_channel": null`: it is not an app or web problem; it fails on every channel.
   - `"affected_passengers"` and `"affected_flights"`: the impact (with set 2026-12-16: 55 passengers on 7 flights; in the December 17 rehearsal: 91 on 7).
   - Closing line: *"Since 10:00, document validation has been failing on departures from MEX: 55 passengers on 7 flights could not check in."*
3. **Athena:** check-in failures per hour, S0 versus S6.
   ```sql
   SELECT hour(date_parse("timestamp", '%m/%d/%Y, %l:%i:%s %p')) AS hour,
          count_if(scenario = 'S0' AND event_type = 'checkin.failed') AS s0_failures,
          count_if(scenario = 'S6' AND event_type = 'checkin.failed') AS s6_failures
   FROM mlops_demo.booking_events
   WHERE batch_date = '2026-12-16' AND scenario IN ('S0', 'S6')
   GROUP BY 1
   ORDER BY 1;
   ```
   Expected result with set 2026-12-16 (key rows):

   | hour | s0_failures | s6_failures |
   | --- | --- | --- |
   | 10 | 2 | 7 |
   | **11** | 0 | **19** |
   | **12** | 1 | **39** |
   | **13** | 1 | **19** |
   | 14 | 2 | 3 |

**What to say:**
- The incident already carries what an agent needs to open the ticket: **which process, since when, for what reason, where and how many passengers are affected**.
- With check-in open 24 h before the flight, detecting this within the next hour leaves time to act before the flights depart. In production the same job runs every hour.

**If there is time left (or in the test sessions):**
- **S7:** the app completes check-in but does not issue the boarding pass (15:00 to 19:00). The incident says `top_reason: BOARDING_PASS_NOT_ISSUED` and `top_channel: app` (set 2026-12-16: 168 passengers on 14 flights).
- **S8:** boarding passes are issued without a completed check-in. A **fixed rule** catches it (`checkin_bp_has_checkin`), so it is `high` and the batch goes to **quarantine**: show S3 → `quarantine/2026-12-16/`.

## 9. Traceability (3 min)

**Show:** CloudWatch → Logs Insights. Select the groups `/aws-glue/jobs/output` and `/aws/lambda/mlops-demo-incident`, and search for the S6 `correlation_id`:

```
fields @timestamp
| filter @message like /2026-12-16-s6-/
| parse @message '"msg": "*"' as step
| parse @message '"component": "*"' as component
| sort @timestamp asc
| display @timestamp, component, step
```

(Time range: last hour.)

Result of the December 17 rehearsal (S6 of set 2026-12-14): 7 rows that tell the whole journey. The log messages are in Spanish; the English meaning is in the last column.

| @timestamp (UTC) | component | step | Meaning |
| --- | --- | --- | --- |
| 21:28:51 | glue-etl | inicio | Job started |
| 21:29:41 | glue-etl | data quality | Data Quality evaluated |
| 21:29:43 | glue-etl | scoring | Model scoring done |
| 21:29:51 | glue-etl | escrito en Iceberg | Written to Iceberg |
| 21:29:51 | glue-etl | resumen escrito | Run summary written |
| 21:31:10 | incident-lambda | resumen leído | Lambda read the summary |
| 21:31:10 | incident-lambda | incidente generado | Incident created |

(The console may show "resumen le\u00eddo": the Lambda escapes accents in its logs. It is cosmetic.)

**Model run history** (optional, group `/aws-glue/jobs/output`):

```
fields @timestamp, correlation_id, model_version, anomalous_windows
| filter msg = "scoring"
| sort @timestamp desc
```

**What to say:**
- Each incident has a **`correlation_id`** that appears in the Glue job logs, the Lambda logs and the JSON. With it the whole journey can be rebuilt: which file arrived, which rules ran, which model version was used and which incident came out.
- That same id goes to the ServiceNow ticket and to Elasticsearch, and **prevents duplicate tickets** if the process is retried.

## 10. Integration and next steps (3 min)

**Show:** the "Integration contract with SOBA" section of `docs/plan.md`.

**What to say:**
- The JSON is a **proposed contract** for SOBA: schema version, severity, findings and sample. Check-in findings add optional fields (reason, channel, origin, affected passengers and flights) without breaking version 1.0. Today it is stored in S3; with one configuration variable (`SOBA_WEBHOOK_URL`) it is sent over HTTP without changing code.
- **Validated in the permanent account:** all 9 scenarios (S0 to S8) gave the expected result.
- **What is missing:**
  - Integration with SOBA, ServiceNow and Elasticsearch (agree with each team on who provides the instances).
  - Running the job every hour instead of once a day (EventBridge Scheduler), to detect in under an hour.
- **Next phase:** automatic retraining, drift monitoring, recalibrating with real data and evaluating the platform metrics dataset (`docs/platform_dataset_analysis.md`).

**Decisions to ask for in the meeting:**
1. Does the JSON contract work for SOBA as it is, including the check-in fields?
2. Who provides ServiceNow and Elasticsearch, and how do we connect?
3. Should S1 (incomplete load) be `high` instead of `medium`?
4. Will the real backend emit check-in events? If so, we adopt its names and fields.

## 11. Likely questions

| Question | Short answer |
| --- | --- |
| Why not use rules only? | Rules see malformed data; S4 and S6 have perfect data and anomalous behavior. Both layers are needed. |
| Why Isolation Forest? | It does not need labeled failure examples (there almost never are any), it is fast, explainable per feature and runs in batch without an endpoint. |
| Why two detectors and not one? | Each process has its own signals. With a single model, a check-in failure got diluted among the booking signals and did not cross the threshold. |
| Where do you see the model results on AWS? | Not in the Data quality tab (that is for Glue rules only): in `results/<run>.json` (`model` section), in the incident and in the `scoring` CloudWatch log. |
| Why not a SageMaker endpoint? | Scoring is batch inside the Glue job: no instance running 24/7. SageMaker is used for training and versioning. |
| Isn't check-in a system problem? | An outage of the service is, and technical monitoring sees it. What we show is a **process** failure: the service responds, but a group of passengers does not finish. That is only visible in the business events. |
| Why Glue if it is batch? Isn't it too late? | In production the same job runs every hour (~2 DPU-hours a day). A check-in problem is detected in under an hour, with margin before the flights depart. |
| Does it work with real data? | The architecture does. The threshold and the features were calibrated with synthetic data; with real data they have to be recalibrated. |
| How much does it cost? | Everything is pay-per-use: a Glue run is 2 to 4 min with 2 DPU; the Lambda and EventBridge cost cents; no endpoints or servers running. |
| What happens if the anomaly repeats tomorrow? | Glue would absorb it into the history as normal; that is why the pipeline gives it feedback (excludes the anomalous run) and keeps detecting it. In production a person or the agent confirms that step. |
| How is the model updated? | A new version is trained, registered and approved in Model Registry; the job always uses the latest approved one, with no deployments. |
| Why doesn't the LLM set the severity? | So that it is deterministic and auditable. The LLM writes the ticket; it does not decide the priority. |
| What if SOBA is down? | The incident is always stored in S3; sending it to the webhook is additional and its failure does not break the flow. |

## Plan B

| If this happens | Do this |
| --- | --- |
| The session expires during the demo (`ExpiredTokenException`) | `aws sso login --profile poc-airlines` (1 minute) and repeat the command; the Glue run that already started keeps going on AWS |
| A Glue run fails live | Show the error in Glue → Runs (it also demonstrates observability) and switch to the results of set 2026-12-14, already in `incidents/` (links in [demo_runs.md](demo_runs.md)) |
| The Lambda is slow | Normal up to ~1 min; meanwhile, show `results/<run>.json`, which already has the finding |
| Athena does not allow queries (no results location) | Show the tables in this script; the numbers come from the same CSV files that were loaded into the table |
| Someone ran the demo set by mistake | Use set 2026-12-17 (`--date 2026-12-17`); S7 also flags 19:00, the rest is the same |
