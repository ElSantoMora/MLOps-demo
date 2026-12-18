# Demo script: anomaly detection on AWS

Duration: ~40 minutes plus questions. Audience: the client and the SOVA, ServiceNow and Elasticsearch teams.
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
| 5 | Launch the live run (S9) | 1 | Terminal or CLI; Glue → Runs |
| 6 | Meanwhile: S0 and S1, already run | 4 | Data quality tab, incident (set 2026-12-14) |
| 7 | Meanwhile: S4, something odd that passes every rule | 5 | Model result, Athena (set 2026-12-14) |
| 8 | Meanwhile: S6 and S7, passengers who cannot check in | 4 | Check-in incident, Athena (set 2026-12-14) |
| 9 | Live result: S9 | 5 | Data quality tab, quarantine, incident with 3 findings, the CSV |
| 10 | Traceability | 3 | CloudWatch Logs Insights with `correlation_id` |
| 11 | Integration and next steps | 3 | Contract with SOVA |
| 12 | Questions | — | — |

**Dynamic:** the scenario set 2026-12-14 (S0 to S8) already ran on December 17 and its results stay in the account. Live, we run only **S9**, a combined scenario (S2 + S3 + S7) prepared for each session, so the audience sees a result produced in that moment. It takes 3 to 5 minutes; blocks 6 to 8 fill that time with the results already there. Step by step for the live run: [live_run.md](live_run.md).

---

## 0. Preparation

**Why it matters:** the account is permanent, so the Data Quality history and the model are already in place (no backfill needed). The results of set 2026-12-14 are shown as they are; each session runs one S9 file live.

| File | Use |
| --- | --- |
| S0 to S8 of 2026-12-14 | Already run on December 17; shown during blocks 6 to 8. Run IDs and links in [demo_runs.md](demo_runs.md) |
| `S9_2026-12-15.csv` | Test run (December 18) |
| `S9_2026-12-17.csv` | Afternoon session, December 18 (the model also flags 19:00) |
| **`S9_2026-12-16.csv`** | **Presentation on December 21** (the cleanest: the model flags exactly 15:00 to 18:00) |

| When | What |
| --- | --- |
| T-60 min | Sign in: `aws sso login --profile poc-airlines`. Validate: `aws sts get-caller-identity --profile poc-airlines` |
| T-50 min | In the terminal: `$env:AWS_PROFILE = "poc-airlines"`, and `terraform -chdir=infra workspace show` must print `poc-airlines` (the scripts read resource names from there) |
| T-45 min | Confirm the session's S9 file is in `raw/scenarios/` (checklist in [live_run.md](live_run.md)) |
| T-30 min | Open the console tabs (list below) in **N. Virginia (us-east-1)**. The account is shared: filter by `mlops-demo` |
| T-15 min | Athena: try one of the queries in [live_run.md](live_run.md). If the console asks for a results location and does not let you save it (the permission set lacks `athena:UpdateWorkGroup`), ask the administrator or use the tables in this script as backup |
| T-10 min | Logs Insights: select the groups `/aws-glue/jobs/output` and `/aws/lambda/mlops-demo-incident` |
| T-5 min | Open the session's S9 CSV in Excel and, only for you, its reference workbook `demo_backup/excel/S9_<date>.xlsx` (anomalies in red and the filters to find them; regenerate with `python data_generator/export_anomalies.py`) |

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

**Live command on December 21** (from PowerShell; it runs in Git Bash underneath). Alternatives and checks in [live_run.md](live_run.md):

```powershell
bash scripts/run_scenario.sh S9 --date 2026-12-16
```

**Timing:** the run takes 2 to 4 min in Glue and about 1 more minute until the incident. Launch it at block 5 and come back to it at block 9.

---

## 1. The problem (2 min)

**What to say:**
- An airline receives thousands of events every day: searches, bookings, payments and check-in.
- There are two different kinds of problems:
  - **The batch arrived broken:** incomplete, with empty fields or with prices in another currency. Rules catch it.
  - **The business behaves oddly:** suddenly many customers cannot find a seat on a route, or passengers on an international flight cannot complete check-in. The data is "well formed" and passes any rule, but something is going on.
- Anyone understands the check-in case: **no check-in, no boarding**. And the system can be "up", responding without errors, while a group of passengers cannot finish. Technical monitoring does not see it.
- Today a person finds out late. The POC detects it automatically and produces an incident that an agent (SOVA) turns into a ticket.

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
4. The incident is stored in S3 and, once SOVA is ready, sent by webhook.

**Highlight:**
- **Serverless:** no servers or endpoints running; you pay per execution.
- **Everything is code:** Terraform creates the whole environment (21 resources). The same code brings up a sandbox or this permanent account.
- The Lambda decides the **severity** with fixed rules, not the LLM: it is auditable.

## 3. The data and the scenarios (3 min)

**Show:** S3 → `raw/baseline/` (14 files) and `raw/scenarios/` (36 files: 9 scenarios × 4 dates). Then the scenario table in the README.

**What to say:**
- The data is synthetic, but it uses **the same schema** as the airline backend the SOVA team tests with, plus 3 check-in columns we defined (28 in total). About 9,000 events per day: ~3,000 searches and bookings and ~5,800 check-in events.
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

## 5. Launch the live run (1 min)

**Run:** `bash scripts/run_scenario.sh S9 --date 2026-12-16` and show the run as *Running* in Glue → Runs.

**What to say:** "This file arrives now, with three problems hidden in it: two that break the data rules and one that only the model can see. While it runs, let me show you what the pipeline found on a previous day."

## 6. Meanwhile: S0 and S1, already run (4 min)

**S0, a normal day.** Explain the Data Quality rules (see `README.md`, "What each part detects"):
- `event_id` complete and unique.
- `flight_id` present in bookings.
- Average price within a reasonable range.
- Every boarding pass has a completed check-in, and every check-in starts between 24 h and 1 h before the flight.
- Row count compared with the history (Anomaly Detection).

**Show the result:**
1. Glue → Runs → the S0 run of 2026-12-14 (link in [demo_runs.md](demo_runs.md)) → **Data quality** tab: all 7 rules *Passed*.
2. S3 → `results/<run>.json`: every rule `Passed` and `"model": null`.
3. S3 → `incidents/`: there is **no** S0 incident.

**What to say:**
- "This may be the most important result: **a normal day makes no noise.** A system that alerts every day ends up ignored."
- During the design we **removed two detectors** that gave false positives on normal days. It was a deliberate decision so that the alert is credible.

**S1, an incomplete batch arrives.** Explain:
- The file was cut off mid-load: only the first hours of the day arrived (~40% of the rows).
- No fixed rule catches it, because nobody wrote "at least 8,500 rows must arrive". **Glue learned it from the history.**

**Show the result:**
1. Glue → Runs → the S1 run → **Data quality** tab: `DetectAnomalies "RowCount"` *Failed*, the others *Passed*.
2. S3 → `incidents/booking_events-2026-12-14-s1-d15a5312.json`. Open it and read:
   - `"source": "glue_dq_anomaly"`
   - `"message": "RowCount of 3500.0 is lower than the detected lower bound of 8525.0."`
   - `"severity": "medium"`
3. That run was excluded from the Data Quality history right after it ran (feedback `EXCLUDE`).

**What to say:**
- The message is **readable by a person and by an LLM**: it says what was measured, what the bound was and how much arrived.
- **Severity:** if a fixed rule fails (corrupt data), it is `high` and the batch goes to quarantine so it does not pollute the lakehouse. If it is a statistical anomaly, it is `medium`.
- **Feedback:** if nobody tells Glue that this was an anomaly, it absorbs it as "normal" and next time it no longer detects it. The pipeline marks that run as excluded from the history automatically. In production a person or the agent would confirm that step.

## 7. Meanwhile: S4, something odd that passes every rule (5 min) ★ key moment

**Explain:**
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
3. S3 → `incidents/booking_events-2026-12-14-s4-80e1d1bf.json`: the same finding with `"severity": "medium"`.
4. **Athena (impact visual):** compare S0 and S4 hour by hour.
   ```sql
   SELECT hour(date_parse("timestamp", '%m/%d/%Y, %l:%i:%s %p')) AS hour,
          count_if(scenario = 'S0' AND event_type = 'booking.seats_unavailable') AS s0_normal,
          count_if(scenario = 'S4' AND event_type = 'booking.seats_unavailable') AS s4_spike
   FROM mlops_demo.booking_events
   WHERE batch_date = '2026-12-14' AND scenario IN ('S0', 'S4')
   GROUP BY 1
   ORDER BY 1;
   ```
   Expected result with set 2026-12-14 (key rows):

   | hour | s0_normal | s4_spike |
   | --- | --- | --- |
   | 12 | 0 | 2 |
   | **13** | 1 | **16** |
   | **14** | 2 | **7** |
   | **15** | 2 | **12** |
   | **16** | 0 | **10** |
   | 17 | 1 | 0 |

   Point out that outside 13 to 16 both scenarios stay between 0 and 2, and that in those four hours S4 shoots up: they are the same hours the model flagged.

**What to say:**
- "This is what rules cannot do: **detect a behavior**, not malformed data."
- The model does not just say "something is off": it says **when, where and why**, which is what the investigator needs.
- It only alerts with **2 or more consecutive** odd hours: a single isolated hour can be noise.

## 8. Meanwhile: S6 and S7, passengers who cannot check in (4 min) ★ the case everyone understands

**Explain:**
- From 10:00 to 14:00, **document validation** fails on international flights departing from Mexico City. The service responds, there are no technical errors: 60% of those passengers simply cannot finish their check-in.
- For technical monitoring everything is green. For the passenger, they cannot board.

**Show the result:**
1. Glue → Runs → the S6 run → **Data quality** tab: once again, **everything *Passed***.
2. S3 → `incidents/booking_events-2026-12-14-s6-1fd0daaa.json`. Read it in business language:
   - `"detector": "checkin"`, `"process": "checkin"`
   - `"anomalous_windows": ["10:00", "11:00", "12:00", "13:00"]`
   - `"top_reason": "DOC_VALIDATION"`: the failure reason.
   - `"top_origin": "MEX"`: where the affected flights depart from.
   - `"top_channel": null`: it is not an app or web problem; it fails on every channel.
   - `"affected_passengers"` and `"affected_flights"`: the impact (91 passengers on 7 flights).
   - Closing line: *"Since 10:00, document validation has been failing on departures from MEX: 91 passengers on 7 flights could not check in."*
3. **Athena:** check-in failures per hour, S0 versus S6.
   ```sql
   SELECT hour(date_parse("timestamp", '%m/%d/%Y, %l:%i:%s %p')) AS hour,
          count_if(scenario = 'S0' AND event_type = 'checkin.failed') AS s0_failures,
          count_if(scenario = 'S6' AND event_type = 'checkin.failed') AS s6_failures
   FROM mlops_demo.booking_events
   WHERE batch_date = '2026-12-14' AND scenario IN ('S0', 'S6')
   GROUP BY 1
   ORDER BY 1;
   ```
   Expected result with set 2026-12-14 (key rows):

   | hour | s0_failures | s6_failures |
   | --- | --- | --- |
   | **10** | 2 | **25** |
   | **11** | 0 | **39** |
   | **12** | 2 | **45** |
   | **13** | 2 | **22** |
   | 14 | 1 | 2 |

**What to say:**
- The incident already carries what an agent needs to open the ticket: **which process, since when, for what reason, where and how many passengers are affected**.
- With check-in open 24 h before the flight, detecting this within the next hour leaves time to act before the flights depart. In production the same job runs every hour.

**S7, as a preview of the live run:** the app completes check-in but does not issue the boarding pass (15:00 to 19:00). Incident `booking_events-2026-12-14-s7-56bfb8ff.json`: `top_reason: BOARDING_PASS_NOT_ISSUED`, `top_channel: app`, 127 passengers on 13 flights. Athena query 2 in [live_run.md](live_run.md) shows completed check-ins against boarding passes per hour.

**If there is time left:** S8, boarding passes issued without a completed check-in. A **fixed rule** catches it (`checkin_bp_has_checkin`), so it is `high` and the batch goes to **quarantine**: show S3 → `quarantine/2026-12-14/`.

## 9. Live result: S9 (5 min)

**Come back to the live run** (the terminal prints the `correlation_id`, the failed rules and the model hours, then the incident). Detail in [live_run.md](live_run.md), "After the run":
1. Glue → Runs → the S9 run → **Data quality** tab: `booking_flight_id_complete` and `total_price_num` *Failed*, the other five *Passed*.
2. S3 → `quarantine/2026-12-16/<run>/`: the file was set aside, it never reached the lakehouse.
3. S3 → `incidents/booking_events-2026-12-16-s9-*.json`: `"severity": "high"`, `"quarantined": true` and **three findings**: two `glue_dq_rule` and the `isolation_forest` finding of the check-in detector (15:00 to 18:00, app, 168 passengers on 14 flights).
4. **The CSV in Excel:** filter `flight_id` blank on bookings, `total_price` above 1,000, and app check-ins from 3 PM without a boarding pass (filters in the reference workbook).

**What to say:** "One file, three problems, one incident. The rules caught the two data problems and stopped the batch; the model caught the one that the data rules cannot see. The agent receives everything together, with severity and evidence."

## 10. Traceability (3 min)

**Show:** CloudWatch → Logs Insights. Select the groups `/aws-glue/jobs/output` and `/aws/lambda/mlops-demo-incident`, and search for the S6 `correlation_id`:

```
fields @timestamp
| filter @message like /2026-12-16-s9-/
| parse @message '"msg": "*"' as step
| parse @message '"component": "*"' as component
| sort @timestamp asc
| display @timestamp, component, step
```

(Time range: last hour.)

Result of the December 17 rehearsal (S6 of set 2026-12-14): 7 rows that tell the whole journey. For S9 the fourth step reads `batch en cuarentena` (batch quarantined) instead of `escrito en Iceberg`. The Glue job messages are in Spanish (the English meaning is in the last column); the Lambda messages are in English.

| @timestamp (UTC) | component | step | Meaning |
| --- | --- | --- | --- |
| 21:28:51 | glue-etl | inicio | Job started |
| 21:29:41 | glue-etl | data quality | Data Quality evaluated |
| 21:29:43 | glue-etl | scoring | Model scoring done |
| 21:29:51 | glue-etl | escrito en Iceberg | Written to Iceberg |
| 21:29:51 | glue-etl | resumen escrito | Run summary written |
| 21:31:10 | incident-lambda | summary read | Lambda read the summary |
| 21:31:10 | incident-lambda | incident created | Incident created |

(Times from the December 17 rehearsal; the Lambda messages were in Spanish then and now read as shown.)

**Model run history** (optional, group `/aws-glue/jobs/output`):

```
fields @timestamp, correlation_id, model_version, anomalous_windows
| filter msg = "scoring"
| sort @timestamp desc
```

**What to say:**
- Each incident has a **`correlation_id`** that appears in the Glue job logs, the Lambda logs and the JSON. With it the whole journey can be rebuilt: which file arrived, which rules ran, which model version was used and which incident came out.
- That same id goes to the ServiceNow ticket and to Elasticsearch, and **prevents duplicate tickets** if the process is retried.

## 11. Integration and next steps (3 min)

**Show:** the "Integration contract with SOVA" section of `docs/plan.md`.

**What to say:**
- The JSON is a **proposed contract** for SOVA: schema version, severity, findings and sample. Check-in findings add optional fields (reason, channel, origin, affected passengers and flights) without breaking version 1.0. Today it is stored in S3; with one configuration variable (`SOBA_WEBHOOK_URL`) it is sent over HTTP without changing code.
- **Validated in the permanent account:** all 9 scenarios (S0 to S8) gave the expected result.
- **What is missing:**
  - Integration with SOVA, ServiceNow and Elasticsearch (agree with each team on who provides the instances).
  - Running the job every hour instead of once a day (EventBridge Scheduler), to detect in under an hour.
- **Next phase:** automatic retraining, drift monitoring, recalibrating with real data and evaluating the platform metrics dataset (`docs/platform_dataset_analysis.md`).

**Decisions to ask for in the meeting:**
1. Does the JSON contract work for SOVA as it is, including the check-in fields?
2. Who provides ServiceNow and Elasticsearch, and how do we connect?
3. Should S1 (incomplete load) be `high` instead of `medium`?
4. Will the real backend emit check-in events? If so, we adopt its names and fields.

## 12. Likely questions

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
| What if SOVA is down? | The incident is always stored in S3; sending it to the webhook is additional and its failure does not break the flow. |

## Plan B

| If this happens | Do this |
| --- | --- |
| The session expires during the demo (`ExpiredTokenException`) | `aws sso login --profile poc-airlines` (1 minute) and repeat the command; the Glue run that already started keeps going on AWS |
| A Glue run fails live | Show the error in Glue → Runs (it also demonstrates observability) and switch to the results of set 2026-12-14, already in `incidents/` (links in [demo_runs.md](demo_runs.md)) |
| The Lambda is slow | Normal up to ~1 min; meanwhile, show `results/<run>.json`, which already has the finding |
| Athena does not allow queries (no results location) | Show the tables in this script; the numbers come from the same CSV files that were loaded into the table |
| Someone ran the S9 file of the day by mistake | Running it again is safe (the batch goes to quarantine and `RowCount` is normal): it only creates a second incident |
