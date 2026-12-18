# tests/

`pytest` from the root (`pytest.ini` adds `ml`, `lambda`, `glue` and `data_generator` to the `pythonpath`). No test touches AWS; `conftest.py` sets `AWS_DEFAULT_REGION` and generates the data once per session in a temporary directory with the default seed.

| File | Covers |
| --- | --- |
| `test_generator.py` | Schema, `event.id` uniqueness, injection of each scenario, determinism, S4 within the DQ range, check-in rules, scenario sets |
| `test_features.py` | Features, consecutive-hours rule, model results per scenario, joblib round trip, check-in detector |
| `test_train.py` | `ml/train.py` produces the bundle, metrics and `metric` lines |
| `test_glue_dq.py` | DQDL ruleset, result parsing, quarantine, `correlation_id`, summary → Lambda |
| `test_lambda.py` | Severity, backfill without incident, handler with a fake S3, failing webhook, logs with `correlation_id` |

`glue/etl_job.py` has no unit test (it needs `awsglue`); its testable logic lives in `glue/dq.py`. Before uploading the job: `python -m py_compile glue/etl_job.py`.
