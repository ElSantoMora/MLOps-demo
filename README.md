# MLOps-demo: anomaly detection on AWS

A proof of concept (POC) that detects anomalies in synthetic airline data and produces a structured incident (JSON) so that an LLM agent (SOBA) can open the ticket. The full design, decisions and timeline are in [docs/plan.md](docs/plan.md). The step-by-step presentation script is in [docs/demo_script.md](docs/demo_script.md).

**Message for the client:** Data Quality *rules* detect whether the batch arrived broken (for example, incomplete); the *model* detects unusual behavior that passes every rule (for example, a spike of unavailable seats on one route, or passengers who cannot complete check-in).

## How it works

Every day a CSV of events arrives (searches, bookings, payments and check-in). A Glue job validates it with **Glue Data Quality**, scores it with an **Isolation Forest** registered in **SageMaker Model Registry**, stores it in an **Iceberg** lakehouse and writes a summary. When the job finishes, **EventBridge** invokes a **Lambda** that turns the summary into an incident with a severity.

```mermaid
flowchart LR
    GEN["Generator<br/>data_generator/"] -->|CSV per day| RAW[("S3 raw/")]
    RAW --> GLUE["Glue ETL job<br/>mlops-demo-etl"]
    subgraph GLUE_STEPS [Inside the Glue job]
        DQ["Glue Data Quality<br/>rules + DetectAnomalies"]
        SCORE["Scoring<br/>Isolation Forest"]
    end
    GLUE --- DQ
    GLUE --- SCORE
    REG["SageMaker<br/>Model Registry"] -->|latest Approved version| SCORE
    GLUE -->|passes the rules| ICE[("Iceberg<br/>mlops_demo.booking_events")]
    GLUE -->|a rule fails| QUA[("S3 quarantine/")]
    GLUE -->|always| RES[("S3 results/run.json")]
    GLUE -->|SUCCEEDED| EB["EventBridge"]
    EB --> LAMBDA["Lambda<br/>mlops-demo-incident"]
    RES --> LAMBDA
    LAMBDA --> INC[("S3 incidents/")]
    LAMBDA -.->|if SOBA_WEBHOOK_URL| SOBA["SOBA → ServiceNow<br/>(another team)"]
    GLUE & LAMBDA -.->|JSON logs with correlation_id| CW["CloudWatch Logs<br/>→ Elasticsearch (another team)"]
```

The model is trained separately, once per environment:

```mermaid
flowchart LR
    BASE[("S3 raw/baseline/<br/>14 normal days")] --> TJ["SageMaker training job<br/>scikit-learn 1.4-2"]
    TJ -->|model.tar.gz| MOD[("S3 models/")]
    MOD --> PKG["Model Registry<br/>mlops-demo-isolation-forest<br/>version N, Approved"]
    PKG --> GLUE["Glue job (scoring)"]
```

### What each part detects

| Detector | What it checks | If it fails |
| --- | --- | --- |
| Static rules | `event_id` complete and unique; `flight_id` present in ≥95% of `booking.*` events; mean `total_price` between 100 and 1000; every boarding pass has a completed check-in; every check-in starts between 24 h and 1 h before departure | Severity `high` and the batch goes to `quarantine/` |
| `DetectAnomalies "RowCount"` | Row count against the history of previous days (FIXED mode) | Severity `medium` |
| Isolation Forest, `booking` detector | Per hour: `unav_count`, `unav_rate` and `zero_rate` | Severity `medium` |
| Isolation Forest, `checkin` detector | Per hour: `ci_fail_rate` and `ci_bp_gap` | Severity `medium` |

The model raises an incident when 2 or more consecutive hours are flagged.

### Scenarios

There are 14 normal days (history) and nine scenarios for the following day (2026-12-14). The partial demo on Monday the 14th used S0, S1 and S4. On December 17 all nine (S0 to S8, set 2026-12-14) were validated in the permanent account; run IDs and links are in [docs/demo_runs.md](docs/demo_runs.md). For the live run there is a combined scenario, S9, with one file per session (2026-12-15, 2026-12-16 and 2026-12-17): `run_scenario.sh S9 --date 2026-12-15`. Step by step in [docs/live_run.md](docs/live_run.md).

| ID | Injection | Detected by | Result validated on AWS |
| --- | --- | --- | --- |
| S0 | None | Nothing | No incident |
| S1 | The file is cut off: only the first hours arrive (~40% of the rows) | `DetectAnomalies "RowCount"` | `medium` incident ("RowCount of 3500.0 is lower than the detected lower bound of 8525.0"); the run is excluded from the history through feedback |
| S2 | 30% of bookings without `flight_id` | Completeness rule | `high` incident + quarantine |
| S3 | `total_price` x18 in 30% of rows | Mean price rule | `high` incident + quarantine |
| S4 | Spike of `seats_unavailable` on JFK-LAX, 13:00 to 17:00 | Model | `medium` incident, hours 13 to 16 |
| S5 | Spike of searches with no results, 09:00 to 12:00 | Model | `medium` incident, hours 9 to 11 |
| S6 | Check-in for flights from MEX fails with `DOC_VALIDATION`, 10:00 to 14:00 | Model (check-in detector) | `medium` incident, hours 10 to 13; `DOC_VALIDATION`, MEX, 91 passengers, 7 flights |
| S7 | The app does not issue the boarding pass, 15:00 to 19:00 | Model (check-in detector) | `medium` incident, hours 15 to 18; app channel, 127 passengers, 13 flights |
| S8 | 4% of boarding passes without a completed check-in | Rule `checkin_bp_has_checkin` | `high` incident + quarantine |
| S9 | S2 + S3 + S7 in one file (live run) | Two static rules + model | Expected: `high` incident + quarantine with 3 findings (validated locally) |

## Deployed services

Everything is created with Terraform in `infra/` (region `us-east-1`, prefix `mlops-demo`; profile `sandbox` or `poc-airlines` depending on the workspace).

| Service | Resource | Purpose |
| --- | --- | --- |
| S3 | `mlops-demo-<account>-us-east-1` | Data, code, lakehouse, results and incidents |
| Glue Data Catalog | Database `mlops_demo`, Iceberg table `booking_events` (created by the job) | Lakehouse |
| Glue | Job `mlops-demo-etl` (Glue 5.1, 2 G.1X workers) | Data Quality, scoring, writing |
| SageMaker | Model Package Group `mlops-demo-isolation-forest` | Model versions |
| SageMaker | Training jobs `mlops-demo-train-*` (created by `backfill.sh`) | Training |
| EventBridge | Rule `mlops-demo-glue-succeeded` | Triggers the Lambda when the job succeeds |
| Lambda | `mlops-demo-incident` (Python 3.12) | Builds the incident JSON |
| CloudWatch Logs | `/aws-glue/jobs/output`, `/aws/lambda/mlops-demo-incident` | Structured logs |
| IAM | Roles `mlops-demo-glue`, `mlops-demo-incident-lambda`, `mlops-demo-sagemaker` | Least-privilege permissions |

### Bucket contents

| Prefix | Contents |
| --- | --- |
| `raw/baseline/`, `raw/scenarios/` | Input CSV files |
| `scripts/glue/` | `etl_job.py`, `dq.py`, `features.py` (uploaded by Terraform) |
| `code/` | Training job code |
| `models/` | `model.tar.gz` artifacts and metrics |
| `lakehouse/` | Iceberg data and metadata |
| `results/<job_run_id>.json` | Summary of each Glue job run |
| `incidents/<correlation_id>.json` | Incidents |
| `quarantine/<date>/<run>/` | Batches that failed a rule |

## Incident examples

Both are real outputs from the sandbox demo. The full contract is in [docs/plan.md](docs/plan.md#integration-contract-with-soba-proposal).

**S1, incomplete load (detected by Data Quality):**

```json
{
  "schema_version": "1.0",
  "correlation_id": "booking_events-2026-12-14-s1-03523c0d",
  "detected_at": "2026-12-14T03:19:21Z",
  "dataset": "booking_events",
  "batch_date": "2026-12-14",
  "severity": "medium",
  "quarantined": false,
  "findings": [
    {
      "source": "glue_dq_anomaly",
      "rule": "DetectAnomalies \"RowCount\"",
      "message": "RowCount of 1200.0 is lower than the detected lower bound of 2805.0."
    }
  ]
}
```

**S4, unavailable seats (detected by the model):**

```json
{
  "schema_version": "1.0",
  "correlation_id": "booking_events-2026-12-14-s4-d13db230",
  "detected_at": "2026-12-14T03:22:49Z",
  "dataset": "booking_events",
  "batch_date": "2026-12-14",
  "severity": "medium",
  "quarantined": false,
  "findings": [
    {
      "source": "isolation_forest",
      "model_version": 1,
      "anomalous_windows": ["13:00", "14:00", "15:00", "16:00"],
      "reason": "unav_count",
      "top_route": "JFK-LAX",
      "min_score": -0.7767,
      "threshold": -0.6854,
      "sample": [
        {"event_id": "booking.seats_unavailable-1797289127986"},
        {"event_id": "booking.seats_unavailable-1797288857379"}
      ]
    }
  ]
}
```

- `severity`: `high` if a static rule fails (`source: glue_dq_rule`); `medium` if there are only anomalies (`glue_dq_anomaly` or `isolation_forest`). The Lambda computes it with fixed rules, not the LLM.
- `correlation_id`: `<dataset>-<date>-<scenario>-<last 8 characters of the job run>`. It appears in every log and prevents duplicate tickets.
- `sample`: up to 5 events from the flagged hours.
- Check-in findings add optional fields: `process`, `top_reason`, `top_channel`, `top_origin`, `affected_passengers` and `affected_flights`.

## How to run the demo

Requirements: Python 3.11, AWS CLI v2 with the `sandbox` profile (or `poc-airlines`), Terraform ≥ 1.6 and Git Bash (Windows) or bash.

```bash
# Local environment and tests
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt   # on Linux/Mac: .venv/bin/python
.venv/Scripts/python -m pytest

# Validate the sandbox credentials
aws sts get-caller-identity --profile sandbox

# Demo on AWS (Git Bash)
scripts/deploy.sh            # terraform apply; asks for "yes"
scripts/backfill.sh          # DQ history (14 runs) + training and registration, ~45 min
scripts/run_scenario.sh S0   # then S1 and S4; scripts/run_scenario.sh S9 --date 2026-12-15 for a live run
scripts/destroy.sh           # deletes the model packages, then terraform destroy; asks for "yes"
```

Important:

- **Each scenario set runs only once per environment.** An anomaly without feedback enters the Data Quality history as a normal value. `demo.py` marks the anomalous run as `EXCLUDE`, and each test session uses a different set of dates (`--date`).
- The Pluralsight sandbox lasts 3 hours and is then deleted. Run the backfill at least 1 hour before the demo. In the permanent account `poc-airlines` the history and the model are already in place.
- `backfill.sh` skips days that already succeeded, so it can be resumed. To avoid spending another training job (the sandbox allows 3): `scripts/backfill.sh --training-job <name>`. Plan B without SageMaker: `scripts/backfill.sh --local-train`.
- The Lambda can take up to ~1 minute to write the incident after the job finishes.

## Where to see the outputs

### In the AWS console (us-east-1)

| What | Where |
| --- | --- |
| Job runs, duration and errors | AWS Glue → ETL jobs → `mlops-demo-etl` → Runs |
| Data Quality results of a run | The run → **Data quality** tab |
| Glue job logs | CloudWatch → Log groups → `/aws-glue/jobs/output` (search for `correlation_id`) and `/aws-glue/jobs/error` |
| Data Quality metrics | CloudWatch → Metrics (Glue Data Quality namespace) |
| Summaries, incidents and quarantine | S3 → bucket `mlops-demo-<account>-us-east-1` → `results/`, `incidents/`, `quarantine/` |
| Lakehouse | Athena → database `mlops_demo` → `select scenario, count(*) from booking_events group by 1` |
| Model | SageMaker → Model registry → `mlops-demo-isolation-forest` (metrics and metadata on each version; requires Studio, otherwise use the CLI below) |
| Training | SageMaker → Training jobs → `mlops-demo-train-*` (Metrics tab) |
| Lambda | Lambda → `mlops-demo-incident` → Monitor → CloudWatch logs |
| Trigger | EventBridge → Rules → `mlops-demo-glue-succeeded` |

> Data Quality results do **not** appear in the "Data quality" tab of the Data Catalog table: the job reads the CSV from S3, not a catalog table, so the results are tied to the job and to the context `booking_events_dq`. Query them with the CLI (below), in `results/` or in CloudWatch. The model results are not part of Data Quality either: they are in the `model` section of `results/<job_run_id>.json`, in the incident and in the `scoring` log line.

### With the AWS CLI

In Git Bash, prefix commands that contain paths such as `/aws-glue/...` with `MSYS_NO_PATHCONV=1`; otherwise Git Bash turns them into Windows paths.

```bash
B=mlops-demo-$(aws sts get-caller-identity --profile sandbox --query Account --output text)-us-east-1

# Glue job runs
aws glue get-job-runs --profile sandbox --job-name mlops-demo-etl \
  --query 'JobRuns[].[StartedOn,JobRunState,ExecutionTime,Arguments."--SCENARIO"]' --output table

# Data Quality results published in Glue
aws glue list-data-quality-results --profile sandbox --query 'Results[].[StartedOn,JobRunId,ResultId]' --output table
aws glue get-data-quality-result --profile sandbox --result-id <ResultId>

# Run summary and incidents
aws s3 ls s3://$B/results/ --profile sandbox
aws s3 cp s3://$B/results/<job_run_id>.json - --profile sandbox
aws s3 ls s3://$B/incidents/ --profile sandbox
aws s3 cp s3://$B/incidents/<correlation_id>.json - --profile sandbox

# Lambda logs (all of them carry correlation_id); the log message text is still in Spanish
MSYS_NO_PATHCONV=1 aws logs filter-log-events --profile sandbox \
  --log-group-name /aws/lambda/mlops-demo-incident --filter-pattern '"incidente generado"' \
  --query 'events[].message' --output text

# Model versions
aws sagemaker list-model-packages --profile sandbox --model-package-group-name mlops-demo-isolation-forest \
  --query 'ModelPackageSummaryList[].[ModelPackageVersion,ModelApprovalStatus,CreationTime]' --output table
```

## Repository layout

| Folder | Contents |
| --- | --- |
| `data_generator/` | Synthetic data (14 days, scenarios S0 to S8 and the combined S9), a local model check and the reference workbooks |
| `ml/` | Features, training and scoring of the Isolation Forest (shared by SageMaker, Glue and the tests) |
| `glue/` | Glue ETL job and Data Quality rules |
| `lambda/` | Lambda that builds the incident JSON |
| `infra/` | Terraform: bucket, Glue, Lambda, EventBridge, Model Registry and roles |
| `scripts/` | `deploy.sh`, `backfill.sh`, `run_scenario.sh`, `destroy.sh` and `demo.py` (boto3) |
| `tests/` | pytest tests (they do not touch AWS) |
| `docs/` | Plan, decisions, SOBA contract, demo script, live run steps and demo run references |

Pinned versions: scikit-learn **1.4.2** must match in `requirements-dev.txt`, in `infra/variables.tf` (Glue) and in the SageMaker container `1.4-2`; if they drift apart, the model may fail to load.

Each folder has a `CLAUDE.md` with the context needed to work on it with Claude Code.
