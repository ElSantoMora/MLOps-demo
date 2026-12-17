# scripts/

Orquestación de la demo. Los `.sh` (Git Bash, LF) cargan `_common.sh` (perfil `sandbox`, Python del venv, verificación de identidad) y llaman a `demo.py`, que usa boto3 y toma los nombres de `terraform -chdir=infra output -json`.

| Script | Qué hace | Crea recursos |
| --- | --- | --- |
| `deploy.sh` | `terraform init` + `apply` (pide "yes") | Sí |
| `backfill.sh [--training-job N | --local-train]` | Sube datos, 14 runs de Glue en modo backfill, entrena y registra el modelo | Sí (runs, training job, model package) |
| `run_scenario.sh S0..S8 [--date AAAA-MM-DD]` | Un run en modo scenario y muestra el incidente (espera hasta 3 min) | Sí (un run) |
| `destroy.sh` | Borra model packages y `terraform destroy` (pide "yes") | Borra todo |

`demo.py` también tiene `upload-data`, `train [--local | --job N]` y `purge-models`.

## Reglas

- Todos crean o borran recursos: pedir confirmación al usuario antes de correrlos.
- Los runs largos van en segundo plano, con log en el scratchpad, y se siguen con un monitor sobre los estados terminales (`SUCCEEDED|FAILED|STOPPED|TIMEOUT|Traceback`).
- Orden de la demo: S0 → S1 → S4, una vez cada uno por backfill.
- Imagen de SageMaker por región en `SKLEARN_IMAGE` (se puede forzar con la variable de entorno del mismo nombre).
