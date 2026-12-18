# CLAUDE.md

MLOps POC on AWS: detects anomalies in synthetic airline events with Glue Data Quality (rules + Anomaly Detection) and an Isolation Forest, and produces an incident JSON for SOVA (another team's LLM agent). Read `README.md` for the flow and the diagrams, and `docs/plan.md` for the design, the SOVA contract and the decisions.

Language: documentation, code comments and docstrings are in **English** (the material is shown to US clients). Replies to the user and commit messages are in Spanish. Log and CLI messages of the Glue job and the scripts are still in Spanish; the Lambda logs are in English (December 18).

## Working rules

- **Ask for confirmation before creating, modifying or deleting AWS resources** (terraform apply/destroy, start-job-run, training jobs, uploading or deleting in S3). Reading (describe, list, get, logs) needs no confirmation.
- Propose a plan before large changes. `docs/plan.md` is the source of truth for the design: if a decision changes, update it in the same commit.
- No credentials in the repo. Access is through the AWS CLI profile `sandbox` or `poc-airlines` (SSO).
- Commit messages in Spanish; do not push unless the user asks.

## Commands

```bash
.venv/Scripts/python -m pytest                  # 56 tests, they do not touch AWS (Linux/Mac: .venv/bin/python)
.venv/Scripts/python data_generator/check_detection.py data_generator/data   # local model check
aws sts get-caller-identity --profile sandbox   # validate credentials
scripts/deploy.sh | backfill.sh | run_scenario.sh S0 [--date 2026-12-14] | destroy.sh   # demo on AWS (Git Bash)
```

The CSV files in `data_generator/data/` are not versioned: `cd data_generator && python generate.py`.

## Architecture, one line per piece

- `data_generator/generate.py`: 14 normal days (2026-11-30 to 2026-12-13) + scenarios S0 to S8 of 2026-12-14 (S6-S8 are check-in) + the combined S9 (S2 + S3 + S7) for the live runs on 2026-12-15 to 2026-12-17, fixed seed. `export_anomalies.py`: reference Excel per CSV.
- `ml/features.py`: hourly features, training, scoring and the model finding. **Shared** by SageMaker (`ml/train.py`), the Glue job and the tests; any change affects all three.
- `glue/etl_job.py` + `glue/dq.py`: DQ → scoring with the latest `Approved` model → Iceberg or `quarantine/` → `results/<job_run_id>.json`.
- EventBridge (job `SUCCEEDED`) → `lambda/handler.py` reads the summary → `lambda/incident.py` builds the incident → `incidents/<correlation_id>.json` (+ optional webhook `SOBA_WEBHOOK_URL`).
- `infra/`: Terraform, local state. `scripts/demo.py`: orchestration with boto3; reads names from `terraform output`.

## Decisions not to undo without discussing them

| Decision | Why |
| --- | --- |
| scikit-learn 1.4.2 in three places: `requirements-dev.txt`, `infra/variables.tf`, SageMaker image `1.4-2` in `scripts/demo.py` | The model is serialized with joblib; training and scoring with different versions can break it. Glue 6.0 (Python 3.13) has no 1.4.2 wheel |
| Glue 5.1 | Python 3.11; Anomaly Detection confirmed working there |
| Terraform, not CloudFormation | The user's decision; ephemeral sandbox, local state |
| `severity`: `high` only if a static rule fails (and quarantine); `medium` if there are only anomalies | Agreed with the user. S1 comes out `medium` |
| `DetectAnomalies` only on `RowCount` | The global completeness of `flight_id` and the mean price of S0 fall outside the history's range (false positive), and S4 moved completeness |
| `flight_id` completeness on `booking.*` as `Mean "booking_flight_id_complete"` | Glue 5.1 rejects `CustomSQL` ("Rule Type: CustomSQL is not valid") |
| `--JOB_RUN_ID` is read from `sys.argv` | Glue reserves it; asking for it in `getResolvedOptions` fails with "conflicting option string" |
| The S4 spike does not change the booking conversion | That way S4 passes every DQ metric and only the model detects it (the demo's message) |
| One Isolation Forest per process (`booking`, `checkin`) in the same bundle | With a single model, the S6 check-in failure got diluted among 5 features and did not cross the threshold |
| Fixed DQ context `booking_events_dq` | The Anomaly Detection history hangs off it; changing it forces a new backfill |
| Incident JSON contract (`schema_version` 1.0) | SOVA consumes it; field changes are coordinated with that team and bump `schema_version` |

## Known pitfalls

- **Data Quality history:** an anomaly without feedback is kept as normal. `demo.py scenario` marks the run's DQ profile with `EXCLUDE` when `DetectAnomalies` fails (also `demo.py dq-feedback <run_id>`). The set 2026-12-14 already ran; each session runs one S9 file (`docs/live_run.md`).
- **Sandbox limits (Pluralsight AI sandbox):** 3 h session, 3 training jobs, Glue 4 DPU and ~6 DPU-hours, 10 roles and 10 Lambdas, regions `us-east-1`/`us-west-2`. A Glue run ≈ 2-3 min with 2 DPU.
- `backfill.sh` skips days already done (`SUCCEEDED` in backfill mode) and accepts `--training-job <name>` to reuse a training run and `--local-train` as plan B.
- Glue takes a few seconds to release a run (`ConcurrentRunsExceeded`); `demo.py` retries.
- The Lambda can take ~65 s to write the incident; `demo.py` waits up to 3 min.
- DQ results do not appear in the catalog table's tab (the job reads the CSV from S3): use `aws glue list-data-quality-results`, `results/` or CloudWatch.
- The AWS documentation does not list which Glue versions support Anomaly Detection in ETL; it was verified in practice on 5.1.

## Windows environment on this machine

- Main shell is PowerShell; the `.sh` files run in Git Bash (`.gitattributes` forces LF).
- `aws` and `terraform` may not be on the PATH of Claude's session: `C:\Users\<user>\AppData\Local\Programs\Amazon\AWSCLIV2\aws.exe` and `C:\Program Files\terraform_1.17.3_windows_amd64\terraform.exe`. In Git Bash: `export PATH="$PATH:/c/Users/<user>/AppData/Local/Programs/Amazon/AWSCLIV2:/c/Program Files/terraform_1.17.3_windows_amd64"`.
- In Git Bash, paths such as `/aws/lambda/...` get converted to Windows paths: prefix with `MSYS_NO_PATHCONV=1`.
- venv Python: `.venv/Scripts/python`. For output with accents: `PYTHONIOENCODING=utf-8`.

## Out of scope (other teams or next phase)

SOVA agent, ServiceNow, Elasticsearch, automatic retraining and drift monitoring.
