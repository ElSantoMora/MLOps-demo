# glue/

Glue ETL job `mlops-demo-etl` (Glue 5.1, Python 3.11, Spark 3.5, Iceberg).

- `etl_job.py`: runs only inside Glue (imports `awsglue`, `awsgluedq`). Steps: read CSV from S3 → underscored columns + `total_price_num` + `booking_flight_id_complete` + `checkin_bp_has_checkin` (join with the batch's `checkin.completed`) + `checkin_in_window` → `EvaluateDataQuality` → scoring with the latest `Approved` model (except `MODE=backfill`) → Iceberg `glue_catalog.mlops_demo.booking_events` (partitioned by `batch_date`) or copy to `quarantine/` → `results/<JOB_RUN_ID>.json`.
- `dq.py`: everything that does not depend on Spark (DQDL ruleset, `ruleOutcomes` parsing, `correlation_id`, summary). Tested in `tests/test_glue_dq.py`. Change the rules here, not in `etl_job.py`.

## Job arguments

Fixed (Terraform): `--BUCKET --DATASET --DATABASE --MODEL_PACKAGE_GROUP`. Per run (`scripts/demo.py`): `--INPUT_KEY --BATCH_DATE --SCENARIO --MODE` (`backfill` | `scenario`).

## What was already learned on AWS

- `--JOB_RUN_ID` is reserved: it does not go in `getResolvedOptions`; it is read from `sys.argv` (`job_run_id()`).
- `CustomSQL` is not valid on Glue 5.1 with `EvaluateDataQuality`; use derived columns + `Mean`/`Completeness`.
- `DetectAnomalies` needs 3 runs of history; afterwards it answers `Passed` or `Failed` with a message such as "RowCount of 1200.0 is lower than the detected lower bound of 2805.0".
- The context `booking_events_dq` must stay fixed: the history depends on it.
- Results are published with `enableDataQualityResultsPublishing` (API `list-data-quality-results`) and as CloudWatch metrics; they do not show up in the catalog table's tab.
- A run takes 2 to 3 min with 2 DPU; each failed run costs sandbox DPU, so validate locally (tests, `py_compile`) before uploading.

## Deploying a change

The code is uploaded to `s3://<bucket>/scripts/glue/` with Terraform (`aws_s3_object`). After editing: tests → `terraform plan` (it must show only updated `aws_s3_object` resources) → ask for confirmation → `terraform apply`.
- The derived check-in columns have a pandas equivalent in `tests/test_generator.py::checkin_rule_values`; if you change one, change the other.
- Since December 17 the CSV has 28 columns: an Iceberg table created with the previous schema rejects the `append`. It does not happen in a new sandbox; in an existing one, drop the table and repeat the backfill.
