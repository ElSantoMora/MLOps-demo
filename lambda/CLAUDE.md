# lambda/

Lambda `mlops-demo-incident` (Python 3.12, no dependencies beyond boto3).

- `handler.py`: receives the EventBridge event `Glue Job State Change` (`SUCCEEDED`), reads `results/<jobRunId>.json`, writes `incidents/<correlation_id>.json` and, if `SOBA_WEBHOOK_URL` is set, sends a POST (a webhook failure is logged but does not bring the Lambda down: the incident is already in S3).
- `incident.py`: pure, tested logic (`tests/test_lambda.py`). Returns `None` for backfill runs or when there are no findings.

## Contract

- The incident schema is the contract with SOVA (`docs/plan.md`). Changing or removing fields bumps `schema_version` and is coordinated with that team; adding optional fields is compatible.
- `severity` with fixed rules: `high` if there is a failed `glue_dq_rule`; `medium` if there are only `glue_dq_anomaly` or `isolation_forest`.
- Logs are JSON with `msg`, `component` and `correlation_id` (acceptance criterion: every log carries `correlation_id`).

## Deploying

Terraform packages `handler.py` and `incident.py` with `archive_file`. `terraform plan` must show only the updated function; ask for confirmation before `apply`.
