# scripts/

Demo orchestration. The `.sh` files (Git Bash, LF) source `_common.sh` (profile from `AWS_PROFILE`, `sandbox` by default; venv Python; identity check) and call `demo.py`, which uses boto3 and takes the names from `terraform -chdir=infra output -json`.

| Script | What it does | Creates resources |
| --- | --- | --- |
| `deploy.sh` | `terraform init` + `apply` (asks for "yes") | Yes |
| `backfill.sh [--training-job N | --local-train]` | Uploads data, 14 Glue runs in backfill mode, trains and registers the model | Yes (runs, training job, model package) |
| `run_scenario.sh S0..S8 [--date YYYY-MM-DD]` | One run in scenario mode and shows the incident (waits up to 3 min) | Yes (one run) |
| `destroy.sh` | Deletes model packages and runs `terraform destroy` (asks for "yes") | Deletes everything |

`demo.py` also has `upload-data`, `train [--local | --job N]`, `purge-models` and `dq-feedback RUN_ID`.

## Rules

- All of them create or delete resources: ask the user for confirmation before running them.
- Long runs go in the background, with a log in the scratchpad, and are followed with a monitor on the terminal states (`SUCCEEDED|FAILED|STOPPED|TIMEOUT|Traceback`).
- Each scenario set (`--date`) runs once per environment; see the set assignment in `docs/demo_script.md`.
- SageMaker image per region in `SKLEARN_IMAGE` (can be forced with the environment variable of the same name).
